"""One disposable, self-contained SQLite sandbox per evaluation run."""

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from dayzero.graph import context_graph
from dayzero.models import (
    Dataset,
    Finding,
    Invoice,
    Order,
    Receipt,
    Registration,
    Requisition,
    Vendor,
)


def number_key(number: str) -> str:
    compact = re.sub("[^A-Z0-9]", "", number.upper())
    return re.sub(r"\d+", lambda m: str(int(m[0])), compact)


def initialize(db: sqlite3.Connection, data: Dataset):
    db.executescript(Path(__file__).with_name("schema.sql").read_text())
    with db:
        db.executemany(
            "INSERT INTO vendors VALUES (?,?)",
            [(v.vendor_id, v.model_dump_json()) for v in data.vendors],
        )
        db.executemany(
            "INSERT INTO orders VALUES (?,?,?)",
            [(p.po_id, p.model_dump_json(), str(p.prior_allocated)) for p in data.orders],
        )
        db.executemany(
            "INSERT INTO receipts VALUES (?,?,?)",
            [(r.receipt_id, r.po_id, r.model_dump_json()) for r in data.receipts],
        )
        db.executemany(
            "INSERT INTO invoices VALUES (?,?,?,?,?)",
            [
                (i.invoice_id, n, i.vendor_id, number_key(i.number), i.model_dump_json())
                for n, i in enumerate(data.invoices)
            ],
        )

        db.execute(
            "INSERT INTO policy VALUES (?,?,?,?)",
            (
                data.as_of.isoformat() if data.as_of else None,
                data.approval_limit_paise,
                data.cooling_days,
                data.require_tax_policy,
            ),
        )
        db.executemany(
            "INSERT INTO registrations VALUES (?,?)",
            [(r.invoice_id, r.model_dump_json()) for r in data.registrations],
        )
        db.executemany(
            "INSERT INTO history VALUES (?,?,?,?)",
            [
                (i.invoice_id, i.vendor_id, number_key(i.number), i.model_dump_json())
                for i in data.history
            ],
        )
        db.executemany(
            "INSERT INTO intake(invoice_id,source) VALUES (?,?)",
            [(d.invoice_id, d.filename) for d in data.documents],
        )
        db.executemany(
            "INSERT INTO requisitions VALUES (?,?)",
            [(r.pr_id, r.model_dump_json()) for r in data.requisitions],
        )
        context_graph.build(db, data)


@dataclass(frozen=True)
class Balance:
    order: Order
    allocated: Decimal
    received: Decimal
    pending: bool
    accepted_on: date | None

    @property
    def available(self):
        return max(Decimal(0), min(self.order.qty, self.received) - self.allocated)


@dataclass(frozen=True)
class Snapshot:
    invoice: Invoice
    vendor: Vendor | None
    balances: dict[str, Balance]
    duplicate: Invoice | None
    replay: str | None
    prior: list[Invoice]
    peers: list[Invoice]
    employee_links: list[str]
    registration: Registration | None
    as_of: date | None
    approval_limit: int | None
    cooling_days: int
    require_tax: bool
    intake: list[Finding]
    requisition: Requisition | None
    spent: int
    receipt: Receipt | None
    receipt_used: bool
    explicit_grn: bool

    @property
    def allocated(self):
        return self.balances[self.invoice.po_id].allocated


def snapshot(db, invoice_id, *, before_invoice=False):
    row = db.execute("SELECT position,body FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    if not row:
        raise KeyError("Unknown invoice")
    position, body = row
    inv = Invoice.model_validate_json(body)
    vendor = db.execute("SELECT body FROM vendors WHERE id=?", (inv.vendor_id,)).fetchone()
    v = Vendor.model_validate_json(vendor[0]) if vendor else None
    as_of, limit, cooling, require_tax = db.execute("SELECT * FROM policy").fetchone()
    as_of = date.fromisoformat(as_of) if as_of else None
    balances = {}
    receipt = None
    explicit_grn = False
    for ref in dict.fromkeys(ref for line in inv.lines for ref in line.references):
        po = db.execute("SELECT body,allocated FROM orders WHERE id=?", (ref,)).fetchone()
        if not po:
            continue
        receipts = [
            Receipt.model_validate_json(r[0])
            for r in db.execute("SELECT body FROM receipts WHERE po_id=?", (ref,))
        ]
        for item in receipts:
            if item.receipt_id == inv.receipt_id:
                receipt = item
        if not inv.receipt_id:
            explicit_grn |= bool(
                db.execute(
                    "SELECT 1 FROM context_edges WHERE src=? AND relation='requires_grn'",
                    ("po:" + ref,),
                ).fetchone()
            )
        # Keep the original claim for the explicit GRN check, but never lend
        # its quantity to another claim unless acceptance is evidenced in time.
        usable = [
            r
            for r in receipts
            if not r.pending and (not as_of or (r.accepted_on and r.accepted_on <= as_of))
        ]
        balances[ref] = Balance(
            Order.model_validate_json(po[0]),
            Decimal(po[1]),
            sum((r.accepted for r in usable), Decimal(0)),
            not receipts or any(r.pending for r in receipts),
            min((r.accepted_on for r in usable if r.accepted and r.accepted_on), default=None),
        )
    reg = db.execute("SELECT body FROM registrations WHERE invoice_id=?", (invoice_id,)).fetchone()
    prior = [
        Invoice.model_validate_json(r[0])
        for r in db.execute("SELECT body FROM history WHERE vendor=? ORDER BY id", (inv.vendor_id,))
    ]
    peers = list(prior)
    for n, raw in db.execute(
        "SELECT position,body FROM invoices WHERE vendor=? AND position!=? ORDER BY position",
        (inv.vendor_id, position),
    ):
        if n < position or limit:
            other = Invoice.model_validate_json(raw)
            peers.append(other)
            if n < position:
                prior.append(other)
    duplicate = next((i for i in prior if number_key(i.number) == number_key(inv.number)), None)
    replay = db.execute("SELECT id FROM history WHERE id=?", (invoice_id,)).fetchone()
    if inv.irn and not replay:
        replay = db.execute(
            """SELECT id FROM history WHERE json_extract(body,'$.irn')=? COLLATE NOCASE
                         UNION ALL SELECT id FROM invoices
                         WHERE position<? AND json_extract(body,'$.irn')=? COLLATE NOCASE LIMIT 1""",
            (inv.irn, position, inv.irn),
        ).fetchone()
    intake = []
    for source, raw in db.execute(
        "SELECT source,findings FROM intake WHERE invoice_id=?", (invoice_id,)
    ):
        if raw is None:
            intake.append(
                Finding(
                    reason="DOCUMENT_PENDING",
                    reference=source,
                    observed="pending",
                    expected="inspected",
                    next_step="Complete document inspection.",
                    disposition="ASK",
                )
            )
        else:
            intake.extend(Finding.model_validate(f) for f in json.loads(raw))
    if db.execute(
        "SELECT 1 FROM context_edges WHERE src=? AND relation='bank_alert'",
        ("vendor:" + inv.vendor_id,),
    ).fetchone() and not any(f.reason == "BANK_CHANGE_UNVERIFIED" for f in intake):
        intake.append(
            Finding(
                reason="BANK_CHANGE_UNVERIFIED",
                reference=inv.vendor_id,
                observed="open bank event",
                expected="verified unchanged master",
                next_step="Treasury must confirm the request independently.",
                disposition="HOLD",
            )
        )
    # Offline comparisons reconstruct the pre-decision view. The live guard always sees
    # every actual commitment, even if another invoice was processed out of order.
    cutoff = position if before_invoice else None
    requisition = None
    spent = 0
    pr_ids = {b.order.pr_id for b in balances.values()}
    if len(pr_ids) == 1 and (pr_id := pr_ids.pop()):
        raw = db.execute("SELECT body FROM requisitions WHERE id=?", (pr_id,)).fetchone()
        if raw:
            requisition = Requisition.model_validate_json(raw[0])
            spent = (
                requisition.prior_spent_paise
                + db.execute(
                    """SELECT coalesce(sum(gross),0) FROM commitments c JOIN invoices i
                       ON c.invoice_id=i.id WHERE pr_id=? AND (? IS NULL OR i.position<?)""",
                    (pr_id, cutoff, cutoff),
                ).fetchone()[0]
            )
    receipt_used = bool(
        inv.receipt_id
        and db.execute(
            """SELECT 1 FROM commitments c JOIN invoices i ON c.invoice_id=i.id
           WHERE receipt_id=? AND (? IS NULL OR i.position<?)
           UNION ALL SELECT 1 FROM history WHERE json_extract(body,'$.receipt_id')=? LIMIT 1""",
            (inv.receipt_id, cutoff, cutoff, inv.receipt_id),
        ).fetchone()
    )
    return Snapshot(
        inv,
        v,
        balances,
        duplicate,
        replay[0] if replay else None,
        prior,
        peers,
        context_graph.employee_links(db, v),
        Registration.model_validate_json(reg[0]) if reg else None,
        as_of,
        limit,
        cooling,
        bool(require_tax),
        intake,
        requisition,
        spent,
        receipt,
        receipt_used,
        explicit_grn,
    )
