"""Deterministic controls over supplied sandbox records. No live registry queries."""

from datetime import timedelta
from difflib import SequenceMatcher

from dayzero.db.store import number_key
from dayzero.models import Finding


def finding(reason, ref, actual, expected, step, action="HOLD"):
    return Finding(
        reason=reason,
        reference=ref,
        observed=str(actual),
        expected=str(expected),
        next_step=step,
        disposition=action,
    )


def due_date(s):
    dates = [b.accepted_on for b in s.balances.values() if b.accepted_on]
    if s.vendor and s.vendor.msme_terms_days and dates:
        return min(dates) + timedelta(days=s.vendor.msme_terms_days)
    return None


def signature(inv):
    return sorted((r.item, r.qty, r.uom, r.unit_paise, r.gst_bps) for r in inv.lines)


def near_duplicate(s):
    i = s.invoice
    strongest = None
    for prior in s.prior:
        if (
            i.entity_id != prior.entity_id
            or abs(i.gross_paise - prior.gross_paise) * 100 > 2 * prior.gross_paise
        ):
            continue
        if (
            i.invoice_date
            and prior.invoice_date
            and abs((i.invoice_date - prior.invoice_date).days) > 30
        ):
            continue
        a, b = number_key(i.number), number_key(prior.number)
        similarity = SequenceMatcher(None, a, b, autojunk=False).ratio()
        if similarity < 0.8 or signature(i) != signature(prior):
            continue
        same_day = bool(i.invoice_date and i.invoice_date == prior.invoice_date)
        action = "HOLD" if same_day and i.gross_paise == prior.gross_paise else "ASK"
        strongest = finding(
            "DUP_NEAR",
            prior.invoice_id,
            i.number,
            prior.number,
            "Compare dates, line items and prior payment evidence.",
            action,
        )
        if action == "HOLD":
            break
    return strongest


def fraud_checks(s):
    inv, v = s.invoice, s.vendor
    if s.replay and not s.duplicate:
        yield finding(
            "PRIOR_DOCUMENT",
            s.replay,
            "reused identity",
            "new invoice and registration",
            "Compare this document with the previous submission.",
        )
    if s.employee_links:
        yield finding(
            "FICTITIOUS_VENDOR_SIGNAL",
            inv.vendor_id,
            "employee overlap on " + ", ".join(s.employee_links),
            "independent vendor",
            "Escalate to treasury for an independent ownership check.",
        )
    if (
        v
        and (v.bank_changed_on or v.maker or v.checker)
        and (
            not v.maker
            or not v.checker
            or v.maker.casefold() == v.checker.casefold()
            or not v.bank_changed_on
            or not s.as_of
            or (s.as_of - v.bank_changed_on).days < s.cooling_days
        )
    ):
        yield finding(
            "BANK_CHANGE_UNVERIFIED",
            v.vendor_id,
            "incomplete bank controls",
            "independent approval and elapsed cooling period",
            "Confirm change history.",
        )
    if not s.duplicate and (near := near_duplicate(s)):
        yield near
    limit = s.approval_limit
    if not limit:
        return
    if inv.gross_paise >= limit:
        yield finding(
            "APPROVAL_REQUIRED",
            inv.invoice_id,
            inv.gross_paise,
            limit,
            "Obtain controller approval for this amount.",
            "ASK",
        )
    elif inv.gross_paise * 10 >= limit * 9:
        for other in s.peers:
            if (
                other.entity_id == inv.entity_id
                and limit * 9 <= other.gross_paise * 10 < limit * 10
                and (
                    not inv.invoice_date
                    or not other.invoice_date
                    or abs((inv.invoice_date - other.invoice_date).days) <= 14
                )
            ):
                yield finding(
                    "SPLIT_INVOICE_SUSPECTED",
                    other.invoice_id,
                    inv.gross_paise + other.gross_paise,
                    limit,
                    "Review related invoices together against the approval limit.",
                    "ASK",
                )
                break


def tax_checks(s):
    i = s.invoice
    reg = s.registration
    for line in i.lines:
        for ref in line.references:
            if ref not in s.balances:
                continue
            policy = s.balances[ref].order.tax_policy
            if not policy:
                if s.require_tax or line.hsn or line.regime or i.irn:
                    yield finding(
                        "TAX_POLICY_MISSING",
                        ref,
                        "missing",
                        "dated tax policy",
                        "Obtain authoritative order tax terms.",
                        "ASK",
                    )
                continue
            if (
                not i.invoice_date
                or not policy.effective_from <= i.invoice_date <= policy.effective_to
            ):
                yield finding(
                    "TAX_POLICY_DATE",
                    ref,
                    i.invoice_date,
                    "covered date",
                    "Verify the applicable tax period.",
                    "ASK",
                )
            if line.hsn != policy.hsn:
                yield finding(
                    "HSN_MISMATCH", ref, line.hsn, policy.hsn, "Confirm item classification."
                )
            regime = "IGST" if policy.sez or i.gstin[:2] != policy.supply_state else "CGST_SGST"
            if line.regime != regime:
                yield finding(
                    "TAX_REGIME_POS_MISMATCH",
                    ref,
                    line.regime,
                    regime,
                    "Confirm place of supply and tax components.",
                )
            if policy.require_irn or policy.max_ack_days is not None or i.irn:
                if not reg or not i.irn or i.irn != reg.verified_irn:
                    yield finding(
                        "EINVOICE_IRN_MISSING_OR_INVALID",
                        i.invoice_id,
                        "unverified",
                        "registry match",
                        "Obtain matching e-invoice registration.",
                    )
                elif policy.max_ack_days is not None and i.invoice_date:
                    days = (
                        (reg.acknowledged_on - i.invoice_date).days if reg.acknowledged_on else None
                    )
                    if days is None or not 0 <= days <= policy.max_ack_days:
                        yield finding(
                            "EINVOICE_30D_IRP_LATE" if policy.max_ack_days == 30 else "IRP_TIMING",
                            i.invoice_id,
                            days,
                            policy.max_ack_days,
                            "Check registration timing.",
                        )
            if policy.require_ims and (not reg or reg.ims != "ACCEPTED"):
                yield finding(
                    "ITC_IMS_REJECTED_OR_MISSING",
                    i.invoice_id,
                    reg.ims if reg else "missing",
                    "accepted",
                    "Reconcile the registry record.",
                    "HOLD" if reg and reg.ims == "REJECTED" else "ASK",
                )
