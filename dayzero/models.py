"""Structured interchange format. INR only. All money is integer paise."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Text = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^\S(?:.*\S)?$")]
Paise = Annotated[int, Field(gt=0, le=10**15)]
Bps = Annotated[int, Field(ge=0, le=10000)]
Qty = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3)]
Balance = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=3)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Vendor(Record):
    vendor_id: Text
    gstin: Text
    active: bool
    bank_ref: Text
    callback_verified: bool
    open_bank_change: bool
    tds_bps: Bps
    master_version: int = Field(default=1, ge=1)
    official_domain: Text | None = None
    address_ref: Text | None = None
    maker: Text | None = None
    checker: Text | None = None
    bank_changed_on: date | None = None
    msme_terms_days: int | None = Field(default=None, ge=1, le=45)


class TaxPolicy(Record):
    """Trusted terms on one order line, configured by the test operator."""

    hsn: Text
    effective_from: date
    effective_to: date
    supply_state: str = Field(pattern=r"^[0-9]{2}$")
    sez: bool
    require_irn: bool
    max_ack_days: int | None = Field(default=None, ge=0)
    require_ims: bool


class Registration(Record):
    invoice_id: Text
    verified_irn: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    acknowledged_on: date | None = None
    ims: Literal["ACCEPTED", "REJECTED", "PENDING", "MISSING"]


class Employee(Record):
    employee_id: Text
    bank_ref: Text
    address_ref: Text | None = None


class Requisition(Record):
    """Trusted gross INR budget. Prior spend covers activity before this batch."""

    pr_id: Text
    entity_id: Text
    approved_paise: Paise
    prior_spent_paise: int = Field(default=0, ge=0, le=10**15)


class Order(Record):
    pr_id: Text | None = None
    po_id: Text
    entity_id: Text
    vendor_id: Text
    item: Text
    uom: Text
    qty: Qty
    unit_paise: Paise
    gst_bps: Bps
    gl_account: Text
    open: bool
    prior_allocated: Balance
    unit_factors: dict[Text, Qty] = Field(default_factory=dict)
    tax_policy: TaxPolicy | None = None

    @model_validator(mode="after")
    def validate_terms(self):
        if self.uom in self.unit_factors or self.prior_allocated > self.qty:
            raise ValueError("Invalid order balance or conflicting unit conversion")
        if self.tax_policy and self.tax_policy.effective_to < self.tax_policy.effective_from:
            raise ValueError("Invalid tax policy period")
        return self


class Receipt(Record):
    receipt_id: Text
    po_id: Text
    accepted: Balance
    pending: bool
    accepted_on: date | None = None


class InvoiceLine(Record):
    po_id: Text
    alternate_po_ids: list[Text] = Field(default_factory=list, max_length=20)
    item: Text
    uom: Text
    qty: Qty
    unit_paise: Paise
    gst_bps: Bps
    hsn: Text | None = None
    regime: Literal["IGST", "CGST_SGST"] | None = None

    @property
    def references(self):
        return [self.po_id, *self.alternate_po_ids]

    @model_validator(mode="after")
    def unique_references(self):
        if len(set(self.references)) != len(self.references):
            raise ValueError("Repeated candidate order")
        return self


class Invoice(InvoiceLine):
    receipt_id: Text | None = None
    invoice_id: Text
    number: Text
    entity_id: Text
    vendor_id: Text
    gstin: Text
    printed_bank_ref: Text | None
    gross_paise: Paise
    note: str = Field(default="", max_length=2000)
    additional_lines: list[InvoiceLine] = Field(default_factory=list, max_length=199)
    invoice_date: date | None = None
    irn: Text | None = None

    @property
    def lines(self):
        return [self, *self.additional_lines]


class Allocation(Record):
    line: int = Field(ge=1)
    po_id: Text
    qty: Qty


class Posting(Record):
    reference: Text
    entity_id: Text
    counterparty: Text
    account: Literal["IC_AR", "IC_AP", "IC_REVENUE", "IC_EXPENSE"]
    side: Literal["DR", "CR"]
    amount_paise: Paise


class Pair(Record):
    reference: Text
    seller: Text
    buyer: Text
    amount_paise: Paise


class ControlBalance(Record):
    receivable: int = Field(ge=0)
    payable: int = Field(ge=0)


class AccountBalance(Record):
    """Debit-positive balances and unsigned period movements in paise."""

    opening: int
    debits: int = Field(ge=0)
    credits: int = Field(ge=0)
    closing: int


class TrialBalance(Record):
    as_of: date
    accounts: dict[Text, AccountBalance] = Field(min_length=1)


class Register(Record):
    """Independent controller export, including zero-activity legal entities."""

    as_of: date | None = None
    balances: dict[Text, ControlBalance] = Field(min_length=1)
    transactions: list[Pair] = Field(min_length=1)
    closing_accounts: dict[Text, dict[Text, int]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_references(self):
        if len({p.reference for p in self.transactions}) != len(self.transactions):
            raise ValueError("Duplicate register reference")
        return self


class Shipment(Record):
    kind: Literal["IN_TRANSIT"]
    pair: Pair
    evidence_id: Text
    approved_by: Text | None = None
    shipped: date
    received: date


class Translation(Record):
    kind: Literal["FX_CORRECTION"]
    pair: Pair
    evidence_id: Text
    approved_by: Text | None = None
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    foreign_minor: Paise
    booked_rate: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=6)]
    verified_rate: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=6)]
    rate_date: date


class Document(Record):
    invoice_id: Text
    filename: Text


class Dataset(Record):
    entities: list[Text] = Field(min_length=1)
    entity_names: dict[Text, Text] = Field(default_factory=dict)
    entity_aliases: dict[Text, list[Text]] = Field(default_factory=dict)
    # Optional trusted crosswalk from vendor invoice ID to the buyer's journal reference.
    intercompany_references: dict[Text, Text] = Field(default_factory=dict)
    vendors: list[Vendor]
    requisitions: list[Requisition] = Field(default_factory=list)
    orders: list[Order]
    receipts: list[Receipt]
    invoices: list[Invoice] = Field(min_length=1)
    postings: list[Posting]
    ic_register: Register | None = None
    trial_balances: dict[Text, TrialBalance] = Field(default_factory=dict)
    adjustments: list[Shipment | Translation] = Field(default_factory=list)
    documents: list[Document] = Field(default_factory=list)
    employees: list[Employee] = Field(default_factory=list)
    history: list[Invoice] = Field(default_factory=list)
    registrations: list[Registration] = Field(default_factory=list)
    as_of: date | None = None
    approval_limit_paise: Paise | None = None
    cooling_days: int = Field(default=2, ge=0)
    require_tax_policy: bool = False

    @model_validator(mode="after")
    def check_keys(self):
        entities = set(self.entities)
        if len(entities) != len(self.entities):
            raise ValueError("Duplicate entity")
        if (self.entity_names.keys() | self.entity_aliases.keys()) - entities:
            raise ValueError("Name for unknown entity")
        if self.intercompany_references:
            buyers = {i.invoice_id: i.entity_id for i in self.invoices}
            journal_buyers: dict[str, set[str]] = {}
            for p in self.postings:
                buyer = p.entity_id if p.account in {"IC_EXPENSE", "IC_AP"} else p.counterparty
                journal_buyers.setdefault(p.reference, set()).add(buyer)
            for invoice_id, ref in self.intercompany_references.items():
                if journal_buyers.get(ref) != {buyers.get(invoice_id)}:
                    raise ValueError(
                        "Intercompany link requires a known invoice and matching buyer"
                    )
        for rows, key in [
            (self.vendors, "vendor_id"),
            (self.requisitions, "pr_id"),
            (self.orders, "po_id"),
            (self.receipts, "receipt_id"),
            (self.invoices, "invoice_id"),
            (self.history, "invoice_id"),
            (self.employees, "employee_id"),
            (self.registrations, "invoice_id"),
        ]:
            if len(rows) != len({getattr(r, key) for r in rows}):
                raise ValueError(f"Duplicate {key}")
        if any(
            p.entity_id not in entities or p.counterparty not in entities for p in self.postings
        ):
            raise ValueError("Unknown intercompany entity")
        if any(p.entity_id not in entities for p in self.orders):
            raise ValueError("Unknown PO entity")
        if len({v.gstin for v in self.vendors}) != len(self.vendors):
            raise ValueError("Ambiguous vendor registration")
        if {r.invoice_id for r in self.registrations} - {i.invoice_id for i in self.invoices}:
            raise ValueError("Registration without invoice")
        if {r.invoice_id for r in self.documents} - {i.invoice_id for i in self.invoices}:
            raise ValueError("Document without invoice")
        if len({a.pair.reference for a in self.adjustments}) != len(self.adjustments) or len(
            {a.evidence_id for a in self.adjustments}
        ) != len(self.adjustments):
            raise ValueError("Duplicate adjustment reference or evidence")
        owners = {pr.pr_id: pr.entity_id for pr in self.requisitions}
        if set(owners.values()) - entities or any(
            p.pr_id and owners.get(p.pr_id) != p.entity_id for p in self.orders
        ):
            raise ValueError("Requisition and PO must have the same known buyer")
        orders = {p.po_id for p in self.orders}
        if any(r.po_id not in orders for r in self.receipts):
            raise ValueError("Orphan goods receipt")
        return self


class Payment(Record):
    entity_id: Text
    vendor_id: Text
    bank_ref: Text
    gl_account: Text
    net_paise: Paise
    currency: Literal["INR"] = "INR"


class Finding(Record):
    reason: Text
    disposition: Literal["HOLD", "ASK"]
    reference: Text
    observed: str
    expected: str
    next_step: str


class Decision(Record):
    invoice_id: Text
    decision: Literal["PAY", "HOLD", "ASK"]
    reasons: list[Text] = Field(min_length=1)
    evidence: list[Finding]
    payment: Payment | None
    guard_intercepted: bool
    allocations: list[Allocation] = Field(default_factory=list)
    release_token: str | None = None
    due_date: date | None = None
    priority: bool = False
