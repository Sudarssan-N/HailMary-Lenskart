"""Typed, indexed relationships in the same transaction as the ledger."""

from hashlib import sha256


def private_node(kind, ref):
    return kind + ":" + sha256(ref.encode()).hexdigest()


def build(db, data):
    edges = []
    for owner in [*data.vendors, *data.employees]:
        node = (
            "vendor:" + owner.vendor_id
            if hasattr(owner, "vendor_id")
            else "employee:" + owner.employee_id
        )
        edges.append((node, "bank", private_node("bank", owner.bank_ref)))
        if owner.address_ref:
            edges.append((node, "address", private_node("address", owner.address_ref)))
    for order in data.orders:
        if order.pr_id:
            edges.append(("po:" + order.po_id, "authorized_by", "pr:" + order.pr_id))
        edges.extend(
            [
                ("po:" + order.po_id, "supplier", "vendor:" + order.vendor_id),
                ("entity:" + order.entity_id, "ordered", "po:" + order.po_id),
            ]
        )
    for receipt in data.receipts:
        edges.append(("po:" + receipt.po_id, "received", "receipt:" + receipt.receipt_id))
    for inv in data.invoices:
        edges.append(("invoice:" + inv.invoice_id, "claims", "vendor:" + inv.vendor_id))
        if inv.receipt_id:
            edges.append(("invoice:" + inv.invoice_id, "claims_grn", "receipt:" + inv.receipt_id))
            edges.append(("po:" + inv.po_id, "requires_grn", "mode:explicit"))
        for line in inv.lines:
            edges.extend(
                ("invoice:" + inv.invoice_id, "references", "po:" + ref) for ref in line.references
            )
    for inv in data.history:
        if inv.receipt_id:
            edges.append(("po:" + inv.po_id, "requires_grn", "mode:explicit"))
        edges.append(("vendor:" + inv.vendor_id, "previous_payment", "history:" + inv.invoice_id))
    db.executemany("INSERT OR IGNORE INTO context_edges VALUES (?,?,?)", edges)


def employee_links(db, vendor):
    if not vendor:
        return []
    targets = [private_node("bank", vendor.bank_ref)]
    if vendor.address_ref:
        targets.append(private_node("address", vendor.address_ref))
    return [
        row[0]
        for row in db.execute(
            """
        SELECT DISTINCT relation FROM context_edges
        WHERE dst IN (?,?) AND src GLOB 'employee:*' ORDER BY relation
        """,
            (targets[0], targets[-1]),
        )
    ]


def record(db, result):
    src = "invoice:" + result.invoice_id
    edges = [(src, "decision", "action:" + result.decision)]
    edges.extend((src, "allocated", "po:" + a.po_id) for a in result.allocations)
    edges.extend((src, "flag", "reason:" + f.reason) for f in result.evidence)
    if result.payment:
        edges.append(("vendor:" + result.payment.vendor_id, "paid", src))
    db.executemany("INSERT OR IGNORE INTO context_edges VALUES (?,?,?)", edges)


def explain(db, invoice_id):
    """One invoice and supporting evidence, without employee or bank identifiers."""
    rows = db.execute(
        """
        WITH related(node) AS (
            SELECT ? UNION SELECT dst FROM context_edges WHERE src=? AND relation IN ('references','claims')
        )
        SELECT src,relation,dst FROM context_edges
        WHERE src IN related AND relation NOT IN ('bank','address','paid','requires_grn')
        ORDER BY src,relation,dst
        """,
        ("invoice:" + invoice_id,) * 2,
    )
    return [list(row) for row in rows]
