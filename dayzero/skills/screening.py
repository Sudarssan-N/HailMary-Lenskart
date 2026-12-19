"""Early warning signals for the matcher. No write access."""

from decimal import ROUND_HALF_UP, Decimal

from dayzero.db.store import Snapshot
from dayzero.gstin import valid_gstin
from dayzero.policy import fraud_checks, purchase_checks, tax_checks


def screen(s: Snapshot) -> list[str]:
    flags = [f.reason for f in s.intake]
    i, v = s.invoice, s.vendor
    if i.note.strip():
        flags.append("unreviewed_text")
    if s.duplicate:
        flags.append("previous_number")
    if not v or not v.active or v.gstin != i.gstin or not valid_gstin(i.gstin):
        flags.append("registration")
    if v and (
        v.open_bank_change
        or not v.callback_verified
        or i.printed_bank_ref not in (None, v.bank_ref)
    ):
        flags.append("beneficiary")
    flags.extend(f.reason for f in purchase_checks(s))
    flags.extend(f.reason for f in fraud_checks(s))
    flags.extend(f.reason for f in tax_checks(s))
    expected = 0
    for line in i.lines:
        subtotal = (line.qty * line.unit_paise).to_integral_value(rounding=ROUND_HALF_UP)
        expected += (subtotal * (1 + Decimal(line.gst_bps) / 10000)).to_integral_value(
            rounding=ROUND_HALF_UP
        )
    if i.gross_paise != expected:
        flags.append("total")
    return list(dict.fromkeys(flags))
