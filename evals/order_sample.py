"""Fixed source checks for one organiser archive. Never consulted by reconciliation."""

import argparse
import json
from pathlib import Path

ARCHIVE = "7e61092c81dad2af509e71d7563c4ca3e4a49b85bf5f7370d57237736d54eb5d"

# Read from original ERP, courier, wallet, refund, COGS, gateway and MT940 records.
# Positive cases were selected by reported category. These are review labels, not
# an estimate of precision/recall or a sample drawn from all incoming orders.
LABELS = (
    ("5000000790", "EXCEPTION", "BULK_AMOUNT", "₹499 sale vs ₹449.10 bulk wallet debit"),
    ("5000073578", "EXCEPTION", "BULK_AMOUNT", "₹2,499 sale vs ₹2,249.10 bulk wallet debit"),
    ("5000001287", "EXCEPTION", "COD_AMOUNT", "Velocity delivery ₹799 vs ₹789 remitted"),
    ("5000038975", "EXCEPTION", "COD_AMOUNT", "Velocity delivery ₹499 vs ₹509 remitted"),
    ("5000005322", "EXCEPTION", "COST_DIFFERENCE", "Same barcode cost ₹180 vs ₹280"),
    ("5000081144", "EXCEPTION", "COST_DIFFERENCE", "Same barcode cost ₹625.75 vs ₹725.75"),
    ("5000011987", "EXCEPTION", "DUPLICATE_REMIT", "Same Shadowfax AWB, ₹499 on 20 and 23 July"),
    ("5000121911", "EXCEPTION", "DUPLICATE_REMIT", "Velocity paid ₹1,999 on 31 Oct and 2 Nov"),
    ("5000000210", "EXCEPTION", "PG_AMOUNT", "₹499 + ₹1,500 sale vs ₹1,974 Easebuzz capture"),
    ("5000035395", "EXCEPTION", "PG_AMOUNT", "₹149 sale vs ₹124 Plural capture"),
    ("5000001758", "EXCEPTION", "REFUND_FAILED", "₹1,500 reversal, OMS gateway status FAILED"),
    ("5000036108", "EXCEPTION", "REFUND_FAILED", "₹2,499 reversal, OMS gateway status FAILED"),
    ("5000000001", "CLOSED", "", "₹1,500 capture, 28 Razorpay rows net to ₹54,699.14 at bank"),
    ("5000000004", "CLOSED", "", "₹499 POS sale, ₹493.70 + ₹99 net matches ₹592.70 at bank"),
    (
        "5000000009",
        "PENDING",
        "BANK_DIFFERENCE",
        "347 MediBuddy orders total ₹7,84,415.08 vs ₹7,84,315.08 at bank. Shared gap.",
    ),
)


def evaluate(db, digest):
    if digest != ARCHIVE:
        return None
    actual = {
        oid: (status, sorted(set(filter(None, (errors + "|" + gaps).split("|")))))
        for oid, status, errors, gaps in db.execute(
            "SELECT order_id,status,errors,gaps FROM orders WHERE order_id IN "
            "(SELECT unnest(?::VARCHAR[]))",
            [[label[0] for label in LABELS]],
        ).fetchall()
    }
    cases = []
    for oid, status, reason, basis in LABELS:
        expected = (status, [reason] if reason else [])
        found = actual.get(oid)
        cases.append(
            {
                "order": oid,
                "expected": expected,
                "observed": found,
                "basis": basis,
                "passed": found == expected,
            }
        )
    return {
        "passed": sum(c["passed"] for c in cases),
        "total": len(cases),
        "cases": cases,
    }


if __name__ == "__main__":
    from dayzero.orders import Orders

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    orders = Orders(parser.parse_args().snapshot)
    with orders.connect() as db:
        result = evaluate(db, orders.summary.get("archive_sha256"))
    if not result:
        parser.error("No source labels for this archive")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(int(result["passed"] != result["total"]))
