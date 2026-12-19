import json
import math
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
from time import perf_counter_ns

from dayzero.db.payments import PaymentHistory
from dayzero.db.store import initialize, snapshot
from dayzero.graph.context_graph import explain
from dayzero.guard.audit_chain import verify_chain, verify_commitments
from dayzero.guard.payment_guard import PaymentGuard
from dayzero.providers.router import Router
from dayzero.skills.explainer_verifier import explain as explain_exception
from dayzero.skills.ic_close import reconcile
from dayzero.skills.intake_quarantine import process_batch
from dayzero.skills.ledgers import verify_ledgers
from dayzero.skills.match_allocator import propose
from dayzero.skills.screening import screen


def run(data, output, *, document_root=None, router=None, ai_documents=False, payment_history=None):
    router = router or Router()
    start = perf_counter_ns()
    latencies, decisions = [], []
    routes = {}
    verified = 0
    usage = defaultdict(Counter)
    provider_totals = defaultdict(Counter)
    with (
        closing(sqlite3.connect(output / "sandbox.sqlite")) as db,
        (output / "explanations.jsonl").open("w") as explanations,
        (output / "trace.jsonl").open("w") as trace,
        (output / "decisions.jsonl").open("w") as results,
    ):

        def log(step, since, **fields):
            elapsed = (perf_counter_ns() - since) / 1e6
            if fields.get("provider", "local") != "local":
                status = fields["status"]
                counters = Counter(
                    attempts=int(status not in {"skipped", "cached"}),
                    received=int(status == "received"),
                    cached=int(status == "cached"),
                    skipped=int(status == "skipped"),
                    tokens_in=fields.get("tokens_in", 0),
                    tokens_out=fields.get("tokens_out", 0),
                    inference_usd=Decimal(str(fields.get("inference_usd", 0))),
                    reserved_usd=Decimal(str(fields.get("reserved_usd", 0))),
                )
                usage[fields["invoice_id"]].update(counters)
                provider_totals[fields.get("model") or fields["provider"]].update(counters)
            trace.write(
                json.dumps(
                    {
                        "step": step,
                        "latency_ms": elapsed,
                        "inference_usd": 0,
                        "provider": "local",
                        "tokens": 0,
                        **fields,
                    }
                )
                + "\n"
            )

        initialize(db, data)
        log("initialize", start, orders=len(data.orders), receipts=len(data.receipts))
        summaries = process_batch(db, data, document_root, log, router, ai_documents=ai_documents)
        (output / "intake.json").write_text(json.dumps(summaries, indent=2) + "\n")
        guard = PaymentGuard(db, PaymentHistory(db, payment_history) if payment_history else None)
        for inv in data.invoices:
            before = perf_counter_ns()
            s = snapshot(db, inv.invoice_id)
            proposal = propose(s)
            log(
                "three_way_match",
                before,
                invoice_id=inv.invoice_id,
                po_id=inv.po_id,
                proposal=proposal,
                receipt_id=inv.receipt_id,
                budget=(
                    {
                        "id": s.requisition.pr_id,
                        "approved": s.requisition.approved_paise,
                        "spent": s.spent,
                        "remaining": max(0, s.requisition.approved_paise - s.spent),
                    }
                    if s.requisition
                    else None
                ),
            )
            screening = perf_counter_ns()
            flags = screen(s)
            if proposal == "PAY" and flags:
                proposal = "ASK"
            log("screen", screening, invoice_id=inv.invoice_id, flags=flags, proposal=proposal)
            checking = perf_counter_ns()
            result = guard.decide(inv.invoice_id, proposal=proposal)
            log(
                "payment_guard",
                checking,
                invoice_id=inv.invoice_id,
                decision=result.decision,
                reasons=result.reasons,
                intercepted=result.guard_intercepted,
                allocations=[a.model_dump(mode="json") for a in result.allocations],
                context=explain(db, inv.invoice_id),
            )
            if result.decision != "PAY":
                started = perf_counter_ns()
                card = explain_exception(result, router, log)
                routes[card["route"]] = routes.get(card["route"], 0) + 1
                verified += int(card["verified"])
                explanations.write(json.dumps(card) + "\n")
                log(
                    "verify_explanation",
                    started,
                    invoice_id=inv.invoice_id,
                    route=card["route"],
                    fallback=card["fallback"],
                    verified=card["verified"],
                    risk_tier=card["risk_tier"],
                )
            results.write(result.model_dump_json() + "\n")
            decisions.append(result)
            latencies.append((perf_counter_ns() - before) / 1e6)
        before = perf_counter_ns()
        ledger = dict(db.execute("SELECT invoice_id,body FROM simulated_payments"))
        if ledger != {
            d.invoice_id: d.payment.model_dump_json() for d in decisions if d.decision == "PAY"
        }:
            raise ValueError("Payment ledger and decisions disagree")
        if not verify_chain(db, guard.head) or not verify_commitments(db):
            raise ValueError("Decision audit verification failed")
        log("verify_payment_ledger", before, payments=len(ledger), audit_head=guard.head)
        (output / "audit.json").write_text(
            json.dumps(
                {
                    "head": guard.head,
                    "decisions": len(decisions),
                    "verified": True,
                    "edges": db.execute("SELECT count(*) FROM context_edges").fetchone()[0],
                },
                indent=2,
            )
            + "\n"
        )
        before = perf_counter_ns()
        close = reconcile(
            data.entities, data.postings, data.adjustments, data.as_of, data.ic_register
        )
        close["ledgers"] = verify_ledgers(data, close)
        log(
            "ic_close",
            before,
            matched=len(close["matched"]),
            exceptions=len(close["exceptions"]),
            balanced=close["balanced"],
            checks=close["checks"],
            adjustments=len(close["adjustments"]),
            transfers=len(close["netting"]["transfers"]) if close["netting"] else 0,
        )
        (output / "close.json").write_text(json.dumps(close, indent=2) + "\n")

    def export_usage(counts):
        return {
            **{
                k: counts[k]
                for k in ("attempts", "received", "cached", "skipped", "tokens_in", "tokens_out")
            },
            "inference_usd": float(counts["inference_usd"]),
            "reserved_usd": float(counts["reserved_usd"]),
        }

    with (output / "inference.jsonl").open("w") as out:
        for d in decisions:
            counts = usage[d.invoice_id]
            out.write(
                json.dumps(
                    {
                        "invoice_id": d.invoice_id,
                        "decision": d.decision,
                        **export_usage(counts),
                    }
                )
                + "\n"
            )
    estimated = router.spent - router.reserved
    timing = {
        "batch_seconds": round((perf_counter_ns() - start) / 1e9, 4),
        "p95_ms": round(sorted(latencies)[math.ceil(0.95 * len(latencies)) - 1], 4),
        "inference_usd_per_invoice": float(estimated / len(decisions)),
        "inference_usd": float(estimated),
        "reserved_usd": float(router.reserved),
        "provider_usage": {name: export_usage(c) for name, c in provider_totals.items()},
        "invoices_with_calls": sum(bool(c["attempts"]) for c in usage.values()),
        "invoices_cache_only": sum(bool(c["cached"] and not c["attempts"]) for c in usage.values()),
        "provider_calls": router.calls,
        "explanation_routes": routes,
        "verified_cards": verified,
    }
    return decisions, close, timing
