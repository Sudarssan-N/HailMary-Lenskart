import argparse
import hashlib
import json
import os
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from dayzero.archive import DAY_ONE, active_folder, build, storage
from dayzero.guard.audit_chain import verify_ledger
from dayzero.models import Dataset, Invoice
from dayzero.pipeline import run
from dayzero.providers.router import Router
from dayzero.review import write_review
from evals.generator import generate
from evals.phase2 import generate_phase2
from evals.scorer import Truth, score


def main():
    parser = argparse.ArgumentParser(description="Day-Zero Close • offline simulation")
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--input", type=Path, help="Directory with dataset.json and optional truth.json"
    )
    source.add_argument(
        "--verify-audit", type=Path, help="Check a completed sandbox against its checkpoint"
    )
    source.add_argument(
        "--replay-drills", type=Path, help="Verify a batch and replay saved guard cases"
    )
    source.add_argument("--resume", type=Path, help="Reopen a local Phase 3 batch with --serve")
    parser.add_argument(
        "--lenskart", type=Path, help="Include the Lenskart sales ZIP in the local close"
    )
    parser.add_argument("--orders", type=Path, help="Published order-close directory for --serve")
    source.add_argument("--seed", type=int, help="Synthetic benchmark seed (default 42)")
    parser.add_argument("--output", type=Path, help="New or empty directory for this sandbox")
    parser.add_argument("--baseline", action="store_true", help="Use the legacy Phase 0 fixtures")
    providers = parser.add_mutually_exclusive_group()
    providers.add_argument(
        "--aws",
        action="store_true",
        help="Enable optional Nova Micro questions and AWS processing of procurement inputs (us-east-1).",
    )
    providers.add_argument(
        "--cloud",
        action="store_true",
        help="Opt in to Bedrock and Vertex for exception prioritization",
    )
    parser.add_argument(
        "--serve", action="store_true", help="Open a loopback review and upload server"
    )
    parser.add_argument("--port", type=int, default=8794, help="Local review port (default 8794)")
    parser.add_argument(
        "--ai-documents",
        action="store_true",
        help="With --aws, also send filtered PDF and scan excerpts to Bedrock for header checks",
    )
    args = parser.parse_args()
    if args.ai_documents and not args.aws:
        parser.error("--ai-documents requires --aws")
    if not 0 <= args.port <= 65535:
        parser.error("Invalid port")
    if args.serve and (args.verify_audit or args.replay_drills):
        parser.error("Verification runs without --serve")
    if (args.orders or args.resume) and not args.serve:
        parser.error("--orders and --resume require --serve")
    if args.resume and (args.ai_documents or args.cloud or args.output or args.baseline):
        parser.error(
            "--resume cannot reprocess a saved batch. Use --aws for optional chat and uploads only."
        )
    root = Path(__file__).resolve().parents[1]
    if args.lenskart and (not args.serve or args.orders):
        parser.error("Use --serve with one of --lenskart ZIP or --orders DIRECTORY")
    home = storage(root)
    if args.serve and not (args.orders or args.lenskart):
        args.orders = active_folder(home)
    if args.serve and not (args.orders or args.lenskart):
        archives = list(root.glob("lenskart-0-day-close-*.zip"))
        if len(archives) > 1:
            parser.error("Select a ZIP with --lenskart")
        args.lenskart = archives[0] if archives else None
    if args.lenskart:
        os.umask(0o077)
        with args.lenskart.open("rb") as source_zip:
            digest = hashlib.file_digest(source_zip, "sha256").hexdigest()
        folder = home / ("lenskart-" + digest[:12])
        if not folder.exists() or (
            not (folder / DAY_ONE).is_dir()
            and json.loads((folder / "summary.json").read_text()).get("snapshot")
        ):
            build(args.lenskart, folder, print)
        args.orders = folder
    # The default buyer ledger has a stable location so reviewer actions survive restarts.
    # Explicit input/seed runs still use a fresh output directory.
    if args.serve and not (args.resume or args.input or args.seed is not None or args.baseline):
        args.input = root / "examples" / "procurement"
        if not args.output and not args.ai_documents and not args.cloud:
            saved = home / "procurement-demo"
            if (saved / "audit.json").is_file():
                args.resume = saved
                args.input = None
            else:
                args.output = saved
    if args.seed is None:
        args.seed = 42
    orders = None
    if args.orders:
        from dayzero.orders import Orders, duckdb

        try:
            orders = Orders(args.orders)
        except (duckdb.Error, KeyError, OSError, ValueError) as exc:
            parser.error(f"Cannot open the published order close: {exc}")
        if args.lenskart and orders.summary.get("archive_sha256") != digest:
            parser.error("The published snapshot does not match the ZIP. Rebuild the snapshot.")
        if not orders.summary.get("stores"):
            parser.error("This older snapshot lacks store data. Rebuild from the Lenskart ZIP.")
    if args.baseline and args.input:
        parser.error("Select --baseline or --input")
    os.umask(0o077)
    path = args.verify_audit or args.replay_drills or args.resume
    if path:
        checkpoint = json.loads((path / "audit.json").read_text())
        uri = (path / "sandbox.sqlite").resolve().as_uri() + "?mode=ro"
        with (
            closing(sqlite3.connect(uri, uri=True)) as db,
            (path / "decisions.jsonl").open() as export,
        ):
            if not verify_ledger(db, checkpoint.get("head"), export):
                raise ValueError("Audit or ledger mismatch")
            if args.resume:
                invoices = [
                    Invoice.model_validate_json(row[0])
                    for row in db.execute("SELECT body FROM invoices ORDER BY position")
                ]
        print("Verified audit chain, exported decisions, payments and allocations.")
        if args.replay_drills:
            from dayzero.finance import Finance

            results = Finance(path).replay()
            for result in results:
                print(
                    result["invoice_id"],
                    result["scenario"],
                    result["decision"],
                    "PASS" if result["passed"] else "FAIL",
                )
            return int(not all(result["passed"] for result in results))
        if args.resume:
            from dayzero.server import serve

            router = Router.aws_only() if args.aws else Router()
            if args.aws:
                timing = json.loads((path / "report.json").read_text(), parse_float=Decimal)[
                    "timing"
                ]
                router.spent = timing["inference_usd"] + timing.get("reserved_usd", 0)
                if not Decimal(router.spent).is_finite() or router.spent < 0:
                    raise ValueError("Invalid saved provider cost")
            serve(args.port, path, invoices, router, orders)
        return 0
    router = Router.aws_only() if args.aws else Router.configured() if args.cloud else Router()
    out = args.output or Path("output") / uuid4().hex[:12]
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        parser.error("Choose a new or empty output directory to avoid overwriting an earlier run.")
    documents = (args.input or out / "synthetic") / "documents"
    if args.input:
        data = Dataset.model_validate_json((args.input / "dataset.json").read_bytes())
        labels = args.input / "truth.json"
        truth = Truth.model_validate_json(labels.read_bytes()) if labels.exists() else None
    else:
        data, truth = (
            generate(args.seed) if args.baseline else generate_phase2(args.seed, documents)
        )
    out.mkdir(parents=True, exist_ok=True)
    if not args.input:
        fixtures = out / "synthetic"
        fixtures.mkdir(exist_ok=True)
        (fixtures / "dataset.json").write_text(data.model_dump_json(indent=2))
        (fixtures / "truth.json").write_text(truth.model_dump_json(indent=2))

    decisions, close, timing = run(
        data,
        out,
        document_root=documents,
        router=router,
        ai_documents=args.ai_documents,
        payment_history=home / "payment-history.sqlite" if args.input else None,
    )
    report = {
        "mode": "simulation",
        "providers": "aws" if args.aws else "bedrock_vertex" if args.cloud else "offline",
        "provider_events": dict(router.events),
        "documents": len(data.documents),
        "ai_documents": args.ai_documents,
        "explanations_verified": timing["verified_cards"],
        "ic_adjustments": len(close["adjustments"]),
        "net_transfers": len(close["netting"]["transfers"]) if close["netting"] else None,
        "source": "external" if args.input else "synthetic",
        "seed": None if args.input else args.seed,
        "entities": len(data.entities),
        "multi_line_invoices": sum(bool(i.additional_lines) for i in data.invoices),
        "control_checks": json.loads((out / "audit.json").read_text()),
        "priority_reviews": sum(d.priority and d.decision != "PAY" for d in decisions),
        "vendors": len(data.vendors),
        "actions": dict(Counter(d.decision for d in decisions)),
        "ic_pairs_matched": len(close["matched"]),
        "ic_exceptions": len(close["exceptions"]),
        "ic_balanced": close["balanced"],
        "ledger_coverage": {
            k: v for k, v in close["ledgers"].items() if k != "group_balances_paise"
        },
        "timing": timing,
        "evaluation": score(truth, decisions, close, timing) if truth else None,
    }
    write_review(out, data, decisions, close, report)
    summary = json.dumps(report, indent=2) + "\n"
    (out / "report.json").write_text(summary)
    print(summary, f"Artifacts in {out}")
    if any(
        k.endswith(("_skipped", "_unavailable", "_invalid_response", "_reserve_exceeded"))
        for k in router.events
    ):
        print(
            "Provider fallback used. See trace.jsonl for status and check your MFA session or budget.",
            file=sys.stderr,
        )
    if args.serve:
        from dayzero.server import serve

        serve(args.port, out, data.invoices, router, orders)
    return int(
        not close["balanced"]
        or (bool(data.trial_balances) and not close["ledgers"]["verified"])
        or bool(truth and report["evaluation"]["severity"]["S0"])
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValidationError as exc:
        sys.exit(
            f"Invalid dataset or labels: {exc.errors(include_input=False, include_context=False)[:3]}"
        )
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(f"Run failed: {exc}")
