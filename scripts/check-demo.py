"""Offline rehearsal from a fresh directory. No credentials or workshop data required."""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check_files():
    raw = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=ROOT
    )
    sensitive = re.compile(
        rb"(?:AKIA|ASIA)[A-Z0-9]{16}|BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|"
        rb"AIza[A-Za-z0-9_-]{35}|sk-[a-zA-Z0-9_-]{40,}"
    )
    flagged = []
    for item in raw.split(b"\0"):
        if not item:
            continue
        path = ROOT / os.fsdecode(item)
        if not path.is_file() or path.is_symlink():
            continue
        if (
            path.suffix.lower() in {".zip", ".duckdb", ".sqlite", ".pem"}
            or item.startswith((b"output/", b"data/"))
            or sensitive.search(path.read_bytes())
        ):
            flagged.append(str(path.relative_to(ROOT)))
    if flagged:
        raise SystemExit("Review possible private files before sharing: " + ", ".join(flagged))
    print("No matches in the working tree for the configured file and credential patterns.")


def check_aws(path):
    """Reprice the synthetic demo from actual token and page counts, offline."""
    from dayzero.providers import aws

    def rows(name):
        with (path / name).open() as stream:
            for line in stream:
                yield json.loads(line, parse_float=Decimal)

    report = json.loads((path / "report.json").read_text(), parse_float=Decimal)
    if report["providers"] != "aws" or not report.get("ai_documents") or report["seed"] != 42:
        raise SystemExit("Expected the seed 42 demo with --aws --ai-documents")
    costs = defaultdict(Counter)
    seen = set()
    for step in rows("trace.jsonl"):
        if step["provider"] == "local":
            continue
        key = step["invoice_id"]
        totals = costs[key]
        if step["status"] == "cached":
            totals["cached"] += 1
            estimate = Decimal(0)
        elif step["status"] == "received":
            seen.add(step["step"])
            totals["attempts"] += 1
            if step["provider"] == "textract":
                estimate = aws.PAGE_USD
            else:
                rate_in, rate_out = aws.RATES[step["model"]]
                estimate = (step["tokens_in"] * rate_in + step["tokens_out"] * rate_out) / 1000000
                for k in ("tokens_in", "tokens_out"):
                    totals[k] += step[k]
        else:
            raise SystemExit(f"Check provider fallback for {key} ({step['status']})")
        if estimate != step["inference_usd"]:
            raise SystemExit(f"Check step estimate for {key}")
        totals["inference_usd"] += estimate
    expected = {
        "ocr_page",
        "extraction_draft",
        "extraction_verify",
        "explanation_draft",
        "explanation_verify",
    }
    if not expected <= seen:
        raise SystemExit(f"Missing live steps: {sorted(expected - seen)}")
    ids = set()
    for bill in rows("inference.jsonl"):
        key = bill["invoice_id"]
        if key in ids or any(
            bill[k] != costs[key][k]
            for k in ("attempts", "cached", "tokens_in", "tokens_out", "inference_usd")
        ):
            raise SystemExit(f"Check invoice usage for {key}")
        ids.add(key)
    timing = report["timing"]
    total = sum(c["inference_usd"] for c in costs.values())
    if (
        ids != {d["invoice_id"] for d in rows("decisions.jsonl")}
        or ids != costs.keys()
        or sum(c["attempts"] for c in costs.values()) != timing["provider_calls"]
        or total <= 0
        or total != timing["inference_usd"]
        or timing["reserved_usd"]
        or not report["evaluation"]["targets_met"]
        or not timing["explanation_routes"].get("bedrock_dual_model")
    ):
        raise SystemExit("AWS coverage, estimates or demo targets failed")
    print(f"Verified {len(ids)} invoice usage records against the trace. Estimated USD {total}.")


def rehearse(directory, aws_run=None):
    from dayzero.finance import Drill, Finance

    def run(*args):
        subprocess.run(
            [ROOT / "run.sh", *args],
            cwd=directory,
            check=True,
            stdout=subprocess.DEVNULL,
            env={**os.environ, "DAYZERO_DATA": str(directory / "verification-history")},
        )

    first, replay = directory / "first", directory / "replay"
    run("--seed", "42", "--output", first)
    run("--input", first / "synthetic", "--output", replay)
    for path in (first, replay):
        run("--verify-audit", path)
        report = json.loads((path / "report.json").read_text())
        if (
            report["evaluation"]["severity"]["S0"]
            or not report["ic_balanced"]
            or report["timing"]["provider_calls"]
            or not (path / "review.html").stat().st_size
        ):
            raise SystemExit("Safety, offline routing or report check failed")

    def decisions(path):
        with (path / "decisions.jsonl").open() as rows:
            for row in map(json.loads, rows):
                row.pop("release_token")
                yield row

    if (
        list(decisions(first)) != list(decisions(replay))
        or (first / "close.json").read_bytes() != (replay / "close.json").read_bytes()
    ):
        raise SystemExit("Decision or close drift on replay")
    print("Fresh input replay matched every decision and close journal. Both audits passed.")
    if aws_run:
        run("--verify-audit", aws_run)
        check_aws(aws_run)
        # The generator evolves. Compare providers on the identical archived source records.
        reference = directory / "aws-input-replay"
        run("--input", aws_run / "synthetic", "--output", reference)
        run("--verify-audit", reference)
        if (
            list(decisions(aws_run)) != list(decisions(reference))
            or (aws_run / "close.json").read_bytes() != (reference / "close.json").read_bytes()
        ):
            raise SystemExit("AWS decision or close drift from offline demo")
        print("AWS and local decisions and close journals match.")
    session = Finance(replay)
    for invoice_id, mode in (
        ("CASE-FLOW", "original"),
        ("CASE-FLOW", "bank_override"),
        ("CASE-FLOW", "wrong_total"),
        ("DOC00000", "future_receipt"),
        ("DOC00000", "future_registration"),
        ("DOC00000", "paid_retry"),
        ("FILE-INJECTION", "original"),
        ("FILE-EMAIL", "original"),
        ("FILE-AMOUNT", "original"),
        ("FILE-SCAN", "original"),
    ):
        result = session.submit(
            Drill(head=session.head, invoice_id=invoice_id, scenario=mode, capture=True)
        )
        if not result["result"]["passed"]:
            raise SystemExit(f"Guard drill failed: {invoice_id} {mode}")
    run("--replay-drills", replay)
    print("Ten captured guard drills passed after ledger verification.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aws-run", type=Path, help="Verify an existing seed 42 AWS demo offline")
    args = parser.parse_args()
    check_files()
    with TemporaryDirectory(prefix="dayzero-") as tmp:
        rehearse(Path(tmp), args.aws_run.resolve() if args.aws_run else None)
