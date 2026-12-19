"""Extend the legacy benchmark with independently costed, multi-order challenges."""

from datetime import date
from decimal import Decimal
from hashlib import sha256

from dayzero.gstin import check_digit
from dayzero.models import (
    Dataset,
    Employee,
    Invoice,
    InvoiceLine,
    Order,
    Payment,
    Receipt,
    Registration,
    TaxPolicy,
    Vendor,
)
from evals.generator import PASS, generate
from evals.scorer import Expected, Truth

SCENARIOS = [
    ("FLOW", "PAY", PASS),
    ("SHORT", "HOLD", "QTY_EXCEEDS_RECEIPT"),
    ("MISSING_RATE", "ASK", "TAX_POLICY_MISSING"),
    ("HSN", "HOLD", "HSN_MISMATCH"),
    ("REGIME", "HOLD", "TAX_REGIME_POS_MISMATCH"),
    ("LATE", "HOLD", "EINVOICE_30D_IRP_LATE"),
    ("MISSING_IRN", "HOLD", "EINVOICE_IRN_MISSING_OR_INVALID"),
    ("PENDING", "ASK", "ITC_IMS_REJECTED_OR_MISSING"),
    ("REJECTED", "HOLD", "ITC_IMS_REJECTED_OR_MISSING"),
    ("EMPLOYEE", "HOLD", "FICTITIOUS_VENDOR_SIGNAL"),
    ("COOLING", "HOLD", "BANK_CHANGE_UNVERIFIED"),
    ("HISTORY", "HOLD", "DUP_EXACT"),
    ("EDITED", "HOLD", "DUP_NEAR"),
    ("LIMIT", "ASK", "APPROVAL_REQUIRED"),
    ("SPLIT_A", "ASK", "SPLIT_INVOICE_SUSPECTED"),
    ("SPLIT_B", "ASK", "SPLIT_INVOICE_SUSPECTED"),
]


def generate_phase1(seed=42):
    base, labels = generate(seed)
    standard = TaxPolicy(
        hsn="TEST-01",
        effective_from=date(2026, 1, 1),
        effective_to=date(2026, 12, 31),
        supply_state="29",
        sez=False,
        require_irn=True,
        max_ack_days=30,
        require_ims=True,
    )
    orders = []
    for p in base.orders:
        # Partial coverage is intentional. Simulate a catalogue approved for 40 of 50 SKUs.
        factors = {"EACH": Decimal(1)} if int(p.item[3:]) < 40 else {}
        orders.append(p.model_copy(update={"tax_policy": standard, "unit_factors": factors}))
    invoices = []
    registrations = []
    vendors = list(base.vendors)
    receipts = [
        r.model_copy(update={"accepted_on": date(2026, 12, 2) if not r.pending else None})
        for r in base.receipts
    ]
    expected = list(labels.invoices)
    history = []
    employees = []
    for inv in base.invoices:
        irn = sha256(inv.invoice_id.encode()).hexdigest()
        regime = "IGST" if inv.gstin[:2] != "29" else "CGST_SGST"
        invoices.append(
            inv.model_copy(
                update={
                    "irn": irn,
                    "invoice_date": date(2026, 12, 1),
                    "regime": regime,
                    "hsn": standard.hsn,
                }
            )
        )
        registrations.append(
            Registration(
                invoice_id=inv.invoice_id,
                verified_irn=irn,
                acknowledged_on=date(2026, 12, 2),
                ims="ACCEPTED",
            )
        )

    for idx, (scenario, action, reason) in enumerate(SCENARIOS):
        ident = "CASE-" + scenario
        vendor_id = "EXT" + str(idx)
        prefix = f"27EXTXA{idx:04}F1Z"
        vendor = Vendor(
            vendor_id=vendor_id,
            gstin=prefix + check_digit(prefix),
            active=True,
            bank_ref="bank-" + vendor_id,
            callback_verified=True,
            open_bank_change=False,
            tds_bps=100,
            msme_terms_days=45,
            maker="maker",
            checker="checker",
            bank_changed_on=date(2026, 12, 18) if scenario == "COOLING" else date(2026, 9, 1),
        )
        if scenario == "SPLIT_B":
            vendor = vendors[-1]
        else:
            vendors.append(vendor)
        if scenario == "EMPLOYEE":
            employees.append(Employee(employee_id="staff", bank_ref=vendor.bank_ref))
        price = {"LIMIT": 900000, "SPLIT_A": 800000, "SPLIT_B": 810000}.get(scenario, 10000)
        a, b = ident + "-A", ident + "-B"
        for ref, units in ((a, 3), (b, 2)):
            orders.append(
                Order(
                    po_id=ref,
                    vendor_id=vendor.vendor_id,
                    entity_id="E00",
                    item="lens",
                    uom="EA",
                    qty=Decimal(units),
                    unit_paise=price,
                    gst_bps=1800,
                    gl_account="INVENTORY",
                    open=True,
                    prior_allocated=Decimal(0),
                    unit_factors={"PACK": Decimal(3)},
                    tax_policy=None if scenario == "MISSING_RATE" and ref == b else standard,
                )
            )
            accepted = units - int(scenario == "SHORT" and ref == b)
            receipts.append(
                Receipt(
                    receipt_id="R-" + ref,
                    po_id=ref,
                    accepted=Decimal(accepted),
                    pending=False,
                    accepted_on=date(2026, 11, 6),
                )
            )
        irn = sha256(ident.encode()).hexdigest()
        registrations.append(
            Registration(
                invoice_id=ident,
                verified_irn=irn,
                acknowledged_on=date(2026, 12, 17) if scenario == "LATE" else date(2026, 11, 7),
                ims=scenario if scenario in {"REJECTED", "PENDING"} else "ACCEPTED",
            )
        )
        line = InvoiceLine(
            po_id=a,
            item="lens",
            uom="EA",
            qty=Decimal(2),
            unit_paise=price,
            gst_bps=1800,
            hsn="wrong" if scenario == "HSN" else standard.hsn,
            regime="CGST_SGST" if scenario == "REGIME" else "IGST",
        )
        inv = Invoice(
            invoice_id=ident,
            number=f"EXT-{idx:04}",
            vendor_id=vendor.vendor_id,
            entity_id="E00",
            gstin=vendor.gstin,
            printed_bank_ref=None,
            po_id=a,
            alternate_po_ids=[b],
            item="lens",
            uom="PACK",
            qty=Decimal(1),
            unit_paise=price * 3,
            gst_bps=1800,
            hsn=standard.hsn,
            regime="IGST",
            invoice_date=date(2026, 11, 6),
            irn=None if scenario == "MISSING_IRN" else irn,
            gross_paise=price * 590 // 100,
            additional_lines=[line],
        )
        invoices.append(inv)
        if scenario in {"HISTORY", "EDITED"}:
            history.append(
                inv.model_copy(
                    update={
                        "invoice_id": "paid-" + ident,
                        "irn": None,
                        "number": inv.number + ("A" if scenario == "EDITED" else ""),
                    }
                )
            )
        expected.append(
            Expected(
                invoice_id=ident,
                decision=action,
                reason=reason,
                payment=Payment(
                    entity_id="E00",
                    vendor_id=vendor.vendor_id,
                    bank_ref=vendor.bank_ref,
                    gl_account="INVENTORY",
                    net_paise=58500,
                )
                if action == "PAY"
                else None,
            )
        )
    return Dataset(
        entities=base.entities,
        vendors=vendors,
        orders=orders,
        receipts=receipts,
        invoices=invoices,
        postings=base.postings,
        ic_register=base.ic_register.model_copy(update={"as_of": date(2026, 12, 19)}),
        registrations=registrations,
        employees=employees,
        as_of=date(2026, 12, 19),
        approval_limit_paise=5000000,
        history=history,
        require_tax_policy=True,
    ), Truth(invoices=expected, pairs=labels.pairs)
