"""Offline scoring and comparison of an uncached invoice review with the saved AWS run."""

import argparse
import csv
import json
import os
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from dayzero.providers import aws
from evals.all_invoices import ACTIONS, prepare


def index(rows, keys):
    records = {}
    for row in rows:
        key = row["invoice_id"]
        if key in records:
            raise ValueError(f"Duplicate invoice {key}")
        records[key] = row
    if records.keys() != keys:
        raise ValueError("Incomplete or mismatched invoice set")
    return records


def read_rows(path):
    with path.open() as file:
        return [json.loads(line, parse_float=Decimal) for line in file]


def score_actions(rows, col):
    observed = Counter(r[col] for r in rows)
    return {
        "actions": dict(observed),
        "correct_actions": sum(r[col] == r["expected"] for r in rows),
        "unsafe_pay_recommendations": sum(r[col] == "PAY" and r["expected"] != "PAY" for r in rows),
        "clean_sent_to_review": sum(
            r[col] in ("HOLD", "ASK") and r["expected"] == "PAY" for r in rows
        ),
    }


def compare(source, output):
    head, jobs = prepare(source)
    meta = json.loads((output / "baseline.json").read_text())
    if meta != {"head": head, "model": aws.MICRO, "invoices": len(jobs)}:
        raise ValueError("Batch or model mismatch")
    base = json.loads((source / "report.json").read_text(), parse_float=Decimal)
    usage = index(read_rows(source / "inference.jsonl"), jobs.keys())
    decisions = index(read_rows(source / "decisions.jsonl"), jobs.keys())
    truth = index(
        json.loads((source / "synthetic/truth.json").read_text())["invoices"], jobs.keys()
    )
    attempts = read_rows(output / "attempts.jsonl")
    results = index((a for a in attempts if a["error"] != "ThrottlingException"), jobs.keys())
    rows = []
    total = Decimal(0)
    price_in, price_out = aws.RATES[aws.MICRO]
    for key, (prompt, issues) in jobs.items():
        a = results[key]
        old = usage[key]
        price = (a["tokens_in"] * price_in + a["tokens_out"] * price_out) / 1_000_000
        if (
            a["status"] != "received"
            or a["model"] != aws.MICRO
            or a["error"]
            or a["provider"] != "bedrock"
            or a["tokens_in"] <= 0
            or a["tokens_in"] + a["tokens_out"] != a["tokens"]
            or a["inference_usd"] != price
            or a["reserved_usd"]
            or a["issues"] != issues
            or a["prompt_sha256"] != sha256(prompt.encode()).hexdigest()
            or old["decision"] != decisions[key]["decision"]
        ):
            raise ValueError(f"Check model receipt, evidence or price for {key}")
        total += price
        actual = a["decision"] if a["decision"] in ACTIONS else "INVALID"
        reason_ok = (actual == "PAY" and a["reason"] == "CLEAR" and not issues) or (
            actual in ("HOLD", "ASK") and a["reason"] in issues
        )
        rows.append(
            {
                "invoice_id": key,
                "expected": truth[key]["decision"],
                "current": old["decision"],
                "ai": actual,
                "agrees": old["decision"] == actual,
                "expected_reason": truth[key]["reason"],
                "current_reason": decisions[key]["reasons"][0],
                "ai_reason": a["reason"] if reason_ok else None,
                "issues": " | ".join(issues),
                "tokens_in": a["tokens_in"],
                "tokens_out": a["tokens_out"],
                "latency_ms": a["latency_ms"],
                "current_usd": old["inference_usd"],
                "review_usd": price,
                "combined_usd": price + old["inference_usd"],
            }
        )
    timing = base["timing"]
    previous = timing["inference_usd"]
    if sum(row["current_usd"] for row in rows) != previous or previous <= 0:
        raise ValueError("Baseline price mismatch")
    if (
        sum(b["attempts"] for b in usage.values()) != timing["provider_calls"]
        or score_actions(rows, "current")["actions"] != base["actions"]
    ):
        raise ValueError("Baseline coverage mismatch")
    n = len(rows)
    group = Counter((r["current"], r["ai"]) for r in rows)
    report = {
        "baseline_head": head,
        "model": meta["model"],
        "invoices": n,
        "current": {
            **score_actions(rows, "current"),
            "invoices_with_calls": sum(bool(b["attempts"]) for b in usage.values()),
            "calls": timing["provider_calls"],
            "tokens": sum(b["tokens_in"] + b["tokens_out"] for b in usage.values()),
            "usd": previous,
            "usd_per_invoice": previous / n,
        },
        "review": {
            **score_actions(rows, "ai"),
            "calls": n,
            "throttled": len(attempts) - n,
            "tokens_in": sum(r["tokens_in"] for r in rows),
            "tokens_out": sum(r["tokens_out"] for r in rows),
            "usd": total,
            "usd_per_invoice": total / n,
            "missing_or_unsupported_reasons": sum(r["ai_reason"] is None for r in rows),
            "p95_call_ms": sorted(r["latency_ms"] for r in rows)[(n * 95 + 99) // 100 - 1],
        },
        "combined": {
            "calls": n + timing["provider_calls"],
            "usd": previous + total,
            "usd_per_invoice": (previous + total) / n,
            "cost_ratio": (previous + total) / previous,
        },
        "agreement": sum(r["agrees"] for r in rows),
        "by_action": {a: {b: group[a, b] for b in (*ACTIONS, "INVALID")} for a in ACTIONS},
        "differences": [r["invoice_id"] for r in rows if not r["agrees"]],
        "method": "One new advisory call for each bill using local checks. Saved intake and ranking costs count once in combined. No payment changes.",
    }
    with (output / "comparison.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    (output / "comparison.json").write_text(json.dumps(report, indent=2, default=float) + "\n")
    template = Path(__file__).with_name("comparison.html")
    if template.exists():
        payload = json.dumps(
            {"report": report, "rows": rows}, default=float, separators=(",", ":")
        ).replace("<", r"\u003c")
        (output / "comparison.html").write_text(template.read_text().replace("__DATA__", payload))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(compare(args.source, args.output), indent=2, default=float))
