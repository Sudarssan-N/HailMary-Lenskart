"""Shared payment identities for structured imports. Only the guard records releases."""

from uuid import uuid4

from dayzero.db.store import number_key


class PaymentHistory:
    def __init__(self, db, path):
        self.db = db
        self.run_id = uuid4().hex
        path.parent.mkdir(parents=True, exist_ok=True)
        # Rollback journals let SQLite commit the sandbox and attached history together.
        db.execute("PRAGMA main.journal_mode=DELETE")
        db.execute("ATTACH DATABASE ? AS registry", (str(path),))
        db.execute("PRAGMA registry.journal_mode=DELETE")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS registry.paid (
                id TEXT PRIMARY KEY, vendor TEXT NOT NULL, number_key TEXT NOT NULL,
                irn TEXT UNIQUE COLLATE NOCASE, receipt_id TEXT UNIQUE,
                body TEXT NOT NULL, run_id TEXT NOT NULL, recorded TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(vendor, number_key)
            );
        """)

    def refresh(self, invoice_id):
        # The guard already holds BEGIN IMMEDIATE on both databases. Copy relevant
        # prior records so drills can reproduce the decision without a live registry.
        if self.db.execute("""
            SELECT 1 FROM main.history h JOIN registry.paid p USING (id)
            WHERE h.body <> p.body LIMIT 1
        """).fetchone():
            raise ValueError("Conflicting payment history. Reconcile the earlier invoice first.")
        self.db.execute(
            """
            INSERT OR IGNORE INTO main.history
            SELECT p.id,p.vendor,p.number_key,p.body FROM registry.paid p, main.invoices i
            WHERE i.id=? AND p.run_id<>? AND (
                p.id=i.id OR p.vendor=i.vendor OR p.irn=json_extract(i.body,'$.irn')
                OR p.receipt_id=json_extract(i.body,'$.receipt_id'))
        """,
            (invoice_id, self.run_id),
        )
        self.db.execute("""
            INSERT OR IGNORE INTO context_edges
            SELECT 'po:'||json_extract(body,'$.po_id'),'requires_grn','mode:explicit'
            FROM history WHERE json_extract(body,'$.receipt_id') IS NOT NULL
        """)

    def record(self, inv):
        self.db.execute(
            """
            INSERT INTO registry.paid(id,vendor,number_key,irn,receipt_id,body,run_id)
            VALUES (?,?,?,?,?,?,?)
        """,
            (
                inv.invoice_id,
                inv.vendor_id,
                number_key(inv.number),
                inv.irn,
                inv.receipt_id,
                inv.model_dump_json(),
                self.run_id,
            ),
        )
