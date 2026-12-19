PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE vendors (id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE orders (id TEXT PRIMARY KEY, body TEXT NOT NULL, allocated TEXT NOT NULL);
CREATE TABLE receipts (
    id TEXT PRIMARY KEY,
    po_id TEXT NOT NULL REFERENCES orders(id),
    body TEXT NOT NULL
);
CREATE INDEX receipt_lookup ON receipts(po_id);
CREATE TABLE invoices (
    id TEXT PRIMARY KEY,
    position INTEGER NOT NULL UNIQUE,
    vendor TEXT NOT NULL,
    number_key TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE INDEX duplicate_lookup ON invoices(vendor, number_key, position);
CREATE TABLE decisions (
    invoice_id TEXT PRIMARY KEY REFERENCES invoices(id),
    body TEXT NOT NULL
);
CREATE TABLE simulated_payments (
    invoice_id TEXT PRIMARY KEY REFERENCES decisions(invoice_id),
    vendor TEXT NOT NULL REFERENCES vendors(id),
    number_key TEXT NOT NULL,
    body TEXT NOT NULL,
    UNIQUE(vendor, number_key)
);

CREATE TABLE context_edges (
    src TEXT NOT NULL, relation TEXT NOT NULL, dst TEXT NOT NULL,
    PRIMARY KEY(src,relation,dst)
);
CREATE INDEX reverse_edge ON context_edges(dst,relation,src);
CREATE TABLE policy (as_of TEXT, approval_limit INTEGER, cooling_days INTEGER NOT NULL, require_tax INTEGER NOT NULL);
CREATE TABLE registrations (invoice_id TEXT PRIMARY KEY REFERENCES invoices(id), body TEXT NOT NULL);
CREATE TABLE history (id TEXT PRIMARY KEY, vendor TEXT NOT NULL, number_key TEXT NOT NULL, body TEXT NOT NULL);
CREATE INDEX history_by_vendor ON history(vendor,number_key);
CREATE TABLE line_allocations (
    invoice_id TEXT NOT NULL REFERENCES simulated_payments(invoice_id),
    line INTEGER NOT NULL, po_id TEXT NOT NULL REFERENCES orders(id), qty TEXT NOT NULL,
    PRIMARY KEY(invoice_id,line,po_id)
);
CREATE TABLE audit (
    seq INTEGER PRIMARY KEY, invoice_id TEXT UNIQUE NOT NULL REFERENCES decisions(invoice_id),
    prev TEXT NOT NULL, digest TEXT NOT NULL
);
CREATE TRIGGER audit_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER audit_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT,'append-only'); END;

CREATE INDEX invoice_irn ON invoices(json_extract(body,'$.irn'),position);
CREATE INDEX historical_irn ON history(json_extract(body,'$.irn'));
CREATE TABLE intake (
    id INTEGER PRIMARY KEY, invoice_id TEXT NOT NULL REFERENCES invoices(id),
    source TEXT NOT NULL, findings TEXT
);
CREATE INDEX intake_by_invoice ON intake(invoice_id);

CREATE TABLE requisitions (id TEXT PRIMARY KEY, body TEXT NOT NULL);
-- Only committed payments consume a PR or reserve an explicit goods receipt.
CREATE TABLE commitments (
    invoice_id TEXT PRIMARY KEY REFERENCES invoices(id),
    pr_id TEXT REFERENCES requisitions(id), receipt_id TEXT UNIQUE,
    gross INTEGER NOT NULL
);
CREATE INDEX by_requisition ON commitments(pr_id);
CREATE INDEX history_receipt ON history(json_extract(body,'$.receipt_id'));
