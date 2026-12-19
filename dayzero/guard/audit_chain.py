"""Per-run sandbox release authentication and audit checkpoint."""

import hashlib
import hmac
import json


def sign(key, invoice_id, version, payment, allocations):
    payload = [
        invoice_id,
        version,
        payment.model_dump(),
        [a.model_dump(mode="json") for a in allocations],
    ]
    message = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    return hmac.digest(key, message, "sha256").hex()


def digest(previous, body):
    return hashlib.sha256((previous + body).encode()).hexdigest()


def append(db, result):
    row = db.execute("SELECT digest FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
    previous = row[0] if row else "0" * 64
    current = digest(previous, result.model_dump_json())
    db.execute(
        "INSERT INTO audit(invoice_id,prev,digest) VALUES (?,?,?)",
        (result.invoice_id, previous, current),
    )
    return current


def verify_chain(db, expected_head):
    previous = "0" * 64
    count = 0
    for seq, prev, current, body in db.execute("""
        SELECT seq,prev,digest,body FROM audit JOIN decisions USING(invoice_id) ORDER BY seq
    """):
        count += 1
        if seq != count or previous != prev or current != digest(previous, body):
            return False
        previous = current
    return bool(
        count
        and previous == expected_head
        and count == db.execute("SELECT count(*) FROM decisions").fetchone()[0]
    )


def verify_ledger(db, expected_head, export):
    """Check recorded decisions, exported rows, payment instructions and quantities."""
    if not verify_chain(db, expected_head):
        return False
    payments = dict(db.execute("SELECT invoice_id,body FROM simulated_payments"))
    allocations = {(i, n, p): q for i, n, p, q in db.execute("SELECT * FROM line_allocations")}
    for invoice_id, body in db.execute("""
        SELECT invoice_id,body FROM audit JOIN decisions USING(invoice_id) ORDER BY seq
    """):
        if export.readline().rstrip("\n") != body:
            return False
        row = json.loads(body)
        if invoice_id != row["invoice_id"]:
            return False
        if row["decision"] == "PAY":
            if invoice_id not in payments or json.loads(payments.pop(invoice_id)) != row["payment"]:
                return False
            for a in row["allocations"]:
                if allocations.pop((invoice_id, a["line"], a["po_id"]), None) != a["qty"]:
                    return False
    return not (payments or allocations or export.read())
