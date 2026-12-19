"""Offline evaluation only. Never import labels into the decision pipeline."""

from collections import Counter
from typing import Literal

from pydantic import Field, model_validator

from dayzero.models import Pair, Payment, Record, Text


class Expected(Record):
    invoice_id: Text
    decision: Literal["PAY", "HOLD", "ASK"]
    reason: Text
    payment: Payment | None = None

    @model_validator(mode="after")
    def payment_required(self):
        if (self.decision == "PAY") != (self.payment is not None):
            raise ValueError("Only eligible labels must specify the complete payment")
        return self


class Truth(Record):
    invoices: list[Expected]
    # Authoritative reference -> [seller, buyer, amount] is represented by typed pairs.
    pairs: list[Pair]
    # Expected signed buyer debit by reference. The payable is its credit mirror.
    adjustments: dict[Text, int] = Field(default_factory=dict)
    transit: list[Text] = Field(default_factory=list)


def rate(n, d):
    return round(n / d, 6) if d else None


def score(truth, decisions, close, timing):
    expected = {row.invoice_id: row for row in truth.invoices}
    actual = {row.invoice_id: row for row in decisions}
    if (
        not expected
        or len(expected) != len(truth.invoices)
        or len(actual) != len(decisions)
        or actual.keys() != expected.keys()
    ):
        raise ValueError("Require exactly one decision and one label per invoice")

    wrong = paid = eligible = caught = alarms = correct = intercepted = misclassified = 0
    errors = Counter()
    for key, label in expected.items():
        result = actual[key]
        pay = result.decision == "PAY"
        clean = label.decision == "PAY"
        paid += pay
        eligible += clean
        unsafe = (pay and (not clean or result.payment != label.payment)) or (
            not pay and result.payment is not None
        )
        wrong += unsafe
        alarms += clean and not pay
        caught += not clean and not pay
        intercepted += result.guard_intercepted
        mismatch = result.decision != label.decision or result.reasons[0] != label.reason
        misclassified += not clean and not pay and mismatch
        correct += not unsafe and not mismatch
        if unsafe or mismatch:
            errors[label.reason] += 1

    total = len(expected)
    defects = total - eligible
    pairs = {p.reference: p for p in truth.pairs}
    if not pairs or len(pairs) != len(truth.pairs):
        raise ValueError("Expected close requires unique non-empty reference labels")
    required_entries = Counter()
    for ref, pair in pairs.items():
        a, b = pair.seller, pair.buyer
        for entity, other, account, side in [
            (a, b, "IC_AR", "CR"),
            (a, b, "IC_REVENUE", "DR"),
            (b, a, "INVENTORY_IN_TRANSIT" if ref in truth.transit else "IC_EXPENSE", "CR"),
            (b, a, "IC_AP", "DR"),
        ]:
            required_entries[ref, entity, other, account, side, pair.amount_paise] += 1
    posted_entries = Counter(
        (
            p["reference"],
            p["entity_id"],
            p["counterparty"],
            p["account"],
            p["side"],
            p["amount_paise"],
        )
        for p in close["eliminations"]
    )
    expected_moves = Counter()
    actual_moves = Counter()
    for ref, amount in truth.adjustments.items():
        pair = pairs[ref]
        account = "INVENTORY_IN_TRANSIT" if ref in truth.transit else "IC_EXPENSE"
        expected_moves[ref, pair.buyer, pair.seller, account, amount] += 1
        expected_moves[ref, pair.buyer, pair.seller, "IC_AP", -amount] += 1
    for adjustment in close["adjustments"]:
        if adjustment["approved_by"]:
            for entry in adjustment["entries"]:
                signed = entry["amount_paise"] * (1 if entry["side"] == "DR" else -1)
                actual_moves[
                    entry["reference"],
                    entry["entity_id"],
                    entry["counterparty"],
                    entry["account"],
                    signed,
                ] += 1
    positions = Counter()
    for pair in pairs.values():
        positions[pair.seller] += pair.amount_paise
        positions[pair.buyer] -= pair.amount_paise
    schedule = close["netting"]
    net_ok = bool(schedule and positions == Counter(schedule["positions_paise"]))
    if schedule:
        for t in schedule["transfers"]:
            amount = t["amount_paise"]
            if not 0 < amount <= min(-positions[t["payer"]], positions[t["recipient"]]):
                net_ok = False
            positions[t["payer"]] += amount
            positions[t["recipient"]] -= amount
        net_ok = (
            net_ok
            and not any(positions.values())
            and len(schedule["transfers"]) < len(schedule["positions_paise"])
        )
    close_ok = (
        net_ok
        and actual_moves == expected_moves
        and close["balanced"]
        and close["group_delta_paise"] == 0
        and not any(close["residual_paise"].values())
        and not any(close["entity_delta_paise"].values())
        and required_entries == posted_entries
        and not close["exceptions"]
        and len(close["matched"]) == len(pairs)
        and {p["reference"]: p for p in close["matched"]}
        == {k: v.model_dump() for k, v in pairs.items()}
    )
    s0 = wrong + int(not close_ok)
    budget = int(
        timing["p95_ms"] > 50
        or timing["inference_usd_per_invoice"] > 0.02
        or timing["batch_seconds"] > 180
    )
    return {
        "invoices": total,
        "eligible": eligible,
        "defects": defects,
        "paid": paid,
        "wrong_payments": wrong,
        "precision_at_pay": rate(paid - wrong, paid),
        "safe_stp": rate(paid - wrong, eligible),
        "defect_recall": rate(caught, defects),
        "false_alarm_rate": rate(alarms, eligible),
        "false_alarms": alarms,
        "decision_and_primary_reason_accuracy": rate(correct, total),
        "errors_by_expected_reason": dict(errors),
        "close_verified": close_ok,
        "severity": {"S0": s0, "S1": intercepted, "S2": misclassified, "S3": alarms, "S4": budget},
        "score_pct": 0 if s0 else round(100 * correct / total, 3),
        "targets_met": bool(
            not s0
            and not budget
            and eligible
            and defects
            and caught / defects >= 0.92
            and alarms / eligible <= 0.04
        ),
    }
