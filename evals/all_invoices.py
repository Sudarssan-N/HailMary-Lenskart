"""One uncached Bedrock recommendation per synthetic invoice, outside the ledger."""

import argparse
import json
import os
import sqlite3
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from queue import SimpleQueue
from threading import local
from time import monotonic, sleep

from dayzero.allocation import allocate
from dayzero.db.store import snapshot
from dayzero.guard.audit_chain import verify_ledger
from dayzero.providers import aws
from dayzero.providers.router import Router
from dayzero.skills.screening import screen

RULES = (
    "Classify one accounts payable invoice. Return only JSON with keys decision "
    "(PAY, HOLD, or ASK) and reason (one exact issue code from the list, or CLEAR). "
    "Amounts are paise. Issues include all three-way match and screening exceptions. "
    "PAY only when issues is empty. HOLD on fraud, duplicates, price, registration, "
    "tax, wrong party, bank, total, exhausted orders or excess quantity. "
    "ASK for pending receipt timing, unresolved units, scan review, missing policy, "
    "approval or split review, or missing/pending IMS. Rejected IMS requires HOLD. "
    "HOLD overrides ASK. Use the most material issue. Invoice: "
)
ACTIONS = ("PAY", "HOLD", "ASK")


def facts(s):
    inv = s.invoice
    _, failures = allocate(s)
    issues = list(dict.fromkeys([*screen(s), *(f.reason for f in failures)]))
    return {
        "gross_paise": inv.gross_paise,
        "lines": [
            {"qty": str(line.qty), "price": line.unit_paise, "gst_bps": line.gst_bps}
            for line in inv.lines
        ],
        "issues": issues,
        "ims": s.registration.ims if s.registration else None,
    }


def prepare(source):
    report = json.loads((source / "report.json").read_text())
    if report["source"] != "synthetic" or report["providers"] != "aws":
        raise ValueError("Supply a saved synthetic AWS batch")
    head = report["control_checks"]["head"]
    uri = (source / "sandbox.sqlite").resolve().as_uri() + "?mode=ro"
    jobs = {}
    used = Counter()
    with (
        closing(sqlite3.connect(uri, uri=True)) as db,
        (source / "decisions.jsonl").open() as export,
    ):
        if not verify_ledger(db, head, export):
            raise ValueError("Baseline ledger failed verification")
        for (key,) in db.execute("SELECT id FROM invoices ORDER BY position"):
            s = snapshot(db, key, before_invoice=True)
            # See only allocations made before this invoice. Never feed its action to the model.
            balances = {
                ref: replace(b, allocated=b.order.prior_allocated + used[ref])
                for ref, b in s.balances.items()
            }
            evidence = facts(replace(s, balances=balances))
            prompt = RULES + json.dumps(evidence, separators=(",", ":"))
            if len(prompt) > 4096:
                raise ValueError("Unsupported prompt length")
            jobs[key] = (prompt, evidence["issues"])
            for ref, qty in db.execute(
                "SELECT po_id,qty FROM line_allocations WHERE invoice_id=?", (key,)
            ):
                used[ref] += Decimal(qty)
    return head, jobs


def review(model, reserve, key, job):
    prompt, issues = job
    # Each invoice starts with an empty cache.
    worker = Router(model, limit=reserve, reserve=reserve, rates=aws.RATES)
    event = {}

    def log(step, start, **fields):
        event.update(fields)

    before = monotonic()
    answer = worker.request("draft", prompt, key, log)
    action = answer.get("decision") if answer else None
    reason = answer.get("reason") if answer else None
    valid = action in ACTIONS
    return {
        **event,
        "latency_ms": round((monotonic() - before) * 1000, 2),
        "decision": action if valid else None,
        "reason": reason if valid and reason in [*issues, "CLEAR"] else None,
        "issues": issues,
        "prompt_sha256": sha256(prompt.encode()).hexdigest(),
    }


def collect(jobs, output, providers, limit, reserve, workers):
    # Keep a separate SDK client and TLS context on each worker.
    available = SimpleQueue()
    for provider in providers:
        available.put(provider)
    thread = local()

    def submit_review(key):
        if not hasattr(thread, "model"):
            thread.model = available.get_nowait()
        return review(thread.model, reserve, key, jobs[key])

    path = output / "attempts.jsonl"
    completed = {}
    spent = Decimal(0)

    def remember(event):
        nonlocal spent
        key = event["invoice_id"]
        if key not in jobs or event["prompt_sha256"] != sha256(jobs[key][0].encode()).hexdigest():
            raise ValueError("Checkpoint does not match prompts")
        if event["error"] == "ThrottlingException":
            return
        if key in completed:
            raise ValueError("Duplicate result in checkpoint")
        spent += Decimal(str(event["inference_usd"])) + Decimal(str(event["reserved_usd"]))
        completed[key] = event

    if path.exists():
        with path.open() as saved:
            for row in saved:
                remember(json.loads(row))
    pending = [k for k in reversed(jobs) if k not in completed]
    retries = Counter()
    active = set()
    stop = False
    started = monotonic()
    with path.open("a", buffering=1) as log, ThreadPoolExecutor(max_workers=workers) as pool:
        while pending or active:
            while (
                pending
                and not stop
                and len(active) < workers
                and spent + (len(active) + 1) * reserve <= limit
            ):
                key = pending.pop()
                active.add(pool.submit(submit_review, key))
            if not active:
                break
            ready, active = wait(active, return_when=FIRST_COMPLETED)
            delay = 0
            for future in ready:
                event = future.result()
                key = event["invoice_id"]
                if event["error"] == "ThrottlingException":
                    # No inference was accepted. Retry only service-rejected throttles.
                    event["reserved_usd"] = 0
                    retries[key] += 1
                    pending.append(key)
                    workers = max(1, workers // 2)
                    delay = max(delay, min(30, 2 ** retries[key]))
                    stop |= retries[key] >= 6
                elif event["status"] in ("unavailable", "reserve_exceeded"):
                    stop = True
                log.write(json.dumps(event) + "\n")
                remember(event)
                n = len(completed)
                if n in (1, 10, len(jobs)) or n % 100 == 0 or event["error"]:
                    print(n, "/", len(jobs), event["status"], event["error"], spent, flush=True)
            if delay and not stop:
                sleep(delay)
    elapsed = monotonic() - started
    print(f"Session {elapsed:.2f}s, {len(completed)} completed, USD {spent}", flush=True)
    with (output / "sessions.jsonl").open("a") as logfile:
        logfile.write(json.dumps({"seconds": elapsed, "completed": len(completed)}) + "\n")
    if pending:
        raise SystemExit("Stopped before all requests. Check errors or remaining budget.")
    return completed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=10, choices=range(1, 17))
    parser.add_argument("--aws", action="store_true", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    head, jobs = prepare(args.source)
    args.output.mkdir(exist_ok=True, parents=True)
    meta = args.output / "baseline.json"
    spec = {"head": head, "model": aws.MICRO, "invoices": len(jobs)}
    if meta.exists() and json.loads(meta.read_text()) != spec:
        raise ValueError("Different batch in output directory")
    meta.write_text(json.dumps(spec) + "\n")
    router = Router.aws_only()
    providers = [router.providers["draft"]]
    for _ in range(args.workers - 1):
        providers.append(Router.aws_only().providers["draft"])
    collect(jobs, args.output, providers, router.limit, router.reserve, args.workers)


if __name__ == "__main__":
    main()
