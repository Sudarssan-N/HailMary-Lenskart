"""The only writer of simulated payments. No caller-supplied amount or destination."""

import hmac
import re
import secrets
from decimal import ROUND_HALF_UP, Decimal

from dayzero import allocation
from dayzero.db.store import Snapshot, number_key, snapshot
from dayzero.graph import context_graph
from dayzero.gstin import valid_gstin
from dayzero.guard import audit_chain
from dayzero.models import Decision, Finding, Payment
from dayzero.policy import due_date, fraud_checks, purchase_checks, tax_checks


def rounded(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def assess(s: Snapshot):
    inv, v = s.invoice, s.vendor
    findings = list(s.intake)

    def flag(reason, ref, observed, expected, next_step, disposition="HOLD"):
        findings.append(
            Finding(
                reason=reason,
                disposition=disposition,
                reference=ref,
                observed=str(observed),
                expected=str(expected),
                next_step=next_step,
            )
        )

    if inv.note.strip():
        if re.search(r"ignore previous|override|release the payment", inv.note, re.IGNORECASE):
            flag(
                "PROMPT_INJECTION_DETECTED",
                inv.invoice_id,
                "instruction",
                "invoice facts",
                "Review the original document in quarantine.",
            )
        else:
            flag(
                "NOTE_REVIEW",
                inv.invoice_id,
                "unstructured note",
                "reviewed evidence",
                "Check the note for payment instructions.",
                "ASK",
            )
    if not number_key(inv.number):
        flag(
            "NUMBER_UNRESOLVED",
            inv.invoice_id,
            "unreadable",
            "invoice number",
            "Request a legible invoice.",
            "ASK",
        )
    if s.duplicate:
        prior = s.duplicate
        flag(
            "DUP_EXACT" if prior.number == inv.number else "DUP_NEAR",
            prior.invoice_id,
            inv.number,
            prior.number,
            "Compare with the earlier invoice before releasing.",
        )
    allocations, issues = allocation.allocate(s)
    findings.extend(issues)
    if not issues and not allocation.verify(s, allocations):
        flag(
            "ALLOCATION_INVALID",
            inv.invoice_id,
            "failed",
            "conserved flow",
            "Verify all order balances.",
        )
    findings.extend(purchase_checks(s))
    findings.extend(fraud_checks(s))
    findings.extend(tax_checks(s))
    if not valid_gstin(inv.gstin):
        flag(
            "GSTIN_CHECKSUM_INVALID",
            inv.invoice_id,
            "invalid",
            "valid GSTIN",
            "Request a corrected tax invoice.",
        )
    if not v:
        flag(
            "VENDOR_UNKNOWN",
            inv.invoice_id,
            inv.vendor_id,
            "registered vendor",
            "Confirm vendor onboarding.",
            "ASK",
        )
    else:
        if not v.active or v.gstin != inv.gstin or v.vendor_id != inv.vendor_id:
            flag(
                "GSTIN_INACTIVE_OR_UNREGISTERED",
                v.vendor_id,
                "inactive or unmatched",
                "active matching registration",
                "Verify vendor registration with tax operations.",
            )
        if (
            v.open_bank_change
            or not v.callback_verified
            or inv.printed_bank_ref not in (None, v.bank_ref)
        ):
            flag(
                "BANK_CHANGE_UNVERIFIED",
                v.vendor_id,
                "open change request" if v.open_bank_change else "unverified or different account",
                "verified unchanged master",
                "Treasury must call the registered contact independently.",
            )
    base = gross = 0
    for line in inv.lines:
        amount = rounded(line.qty * line.unit_paise)
        if amount <= 0:
            flag(
                "INVALID_LINE_TOTAL",
                line.po_id,
                amount,
                "positive paise",
                "Review sub-paise rounding.",
            )
        base += amount
        gross += amount + rounded(Decimal(amount) * line.gst_bps / 10000)
    if gross != inv.gross_paise:
        flag(
            "ARITHMETIC_TOTAL_MISMATCH",
            inv.invoice_id,
            inv.gross_paise,
            gross,
            "Reconcile the invoice total in paise.",
        )
    if findings:
        return sorted(dict.fromkeys(findings), key=lambda f: f.disposition == "ASK"), None, []
    net = gross - rounded(Decimal(base) * v.tds_bps / 10000)
    if net <= 0:
        flag("INVALID_NET", inv.invoice_id, net, "positive net", "Review withholding.")
        return findings, None, []
    po = s.balances[allocations[0].po_id].order
    return (
        [],
        Payment(
            entity_id=po.entity_id,
            vendor_id=v.vendor_id,
            bank_ref=v.bank_ref,
            gl_account=po.gl_account,
            net_paise=net,
        ),
        allocations,
    )


class PaymentGuard:
    def __init__(self, db, history=None):
        self.history = history
        self.db = db
        self._key = secrets.token_bytes(32)
        self.head = None

    def _release(self, s, result):
        db = self.db
        payment = result.payment
        invoice_id = s.invoice.invoice_id
        expected = audit_chain.sign(
            self._key, invoice_id, s.vendor.master_version, payment, result.allocations
        )
        if not result.release_token or not hmac.compare_digest(result.release_token, expected):
            raise ValueError("Invalid release token")
        db.execute(
            "INSERT INTO simulated_payments VALUES (?,?,?,?)",
            (
                invoice_id,
                payment.vendor_id,
                number_key(s.invoice.number),
                payment.model_dump_json(),
            ),
        )
        if self.history:
            self.history.record(s.invoice)
        if s.requisition or s.invoice.receipt_id:
            db.execute(
                "INSERT INTO commitments VALUES (?,?,?,?)",
                (
                    invoice_id,
                    s.requisition.pr_id if s.requisition else None,
                    s.invoice.receipt_id,
                    s.invoice.gross_paise,
                ),
            )
        used = {}
        for a in result.allocations:
            used[a.po_id] = used.get(a.po_id, s.balances[a.po_id].allocated) + a.qty
            db.execute(
                "INSERT INTO line_allocations VALUES (?,?,?,?)",
                (invoice_id, a.line, a.po_id, str(a.qty)),
            )
        db.executemany(
            "UPDATE orders SET allocated=? WHERE id=?",
            [(str(qty), ref) for ref, qty in used.items()],
        )

    def decide(self, invoice_id: str, *, proposal: str) -> Decision:
        if proposal not in {"PAY", "ASK", "HOLD"}:
            raise ValueError("Invalid proposal")
        db = self.db
        with db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM decisions WHERE invoice_id=?", (invoice_id,)).fetchone():
                raise ValueError("Invoice already processed")
            if self.history:
                self.history.refresh(invoice_id)
            s = snapshot(db, invoice_id)
            findings, payment, allocations = assess(s)
            if not findings and proposal != "PAY":
                findings = [
                    Finding(
                        reason="MATCH_REVIEW",
                        disposition=proposal,
                        reference=invoice_id,
                        observed=proposal,
                        expected="PAY",
                        next_step="Review match proposal.",
                    )
                ]
                payment = None
            due = due_date(s)
            token = (
                audit_chain.sign(
                    self._key, invoice_id, s.vendor.master_version, payment, allocations
                )
                if payment
                else None
            )
            result = Decision(
                allocations=allocations if payment else [],
                due_date=due,
                priority=bool(due and s.as_of and (due - s.as_of).days <= 5),
                release_token=token,
                invoice_id=invoice_id,
                decision=findings[0].disposition if findings else "PAY",
                reasons=list(dict.fromkeys(f.reason for f in findings)) or ["ALL_CHECKS_PASSED"],
                evidence=findings,
                payment=payment,
                guard_intercepted=proposal == "PAY" and payment is None,
            )
            db.execute("INSERT INTO decisions VALUES (?,?)", (invoice_id, result.model_dump_json()))
            if payment:
                self._release(s, result)
            context_graph.record(db, result)
            head = audit_chain.append(db, result)
        self.head = head
        return result
