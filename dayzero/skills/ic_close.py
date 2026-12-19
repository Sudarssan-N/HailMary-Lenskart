"""Reconcile the supplied intercompany subledger. Never plug a difference."""

from collections import defaultdict
from decimal import ROUND_HALF_UP

from dayzero.models import Pair, Posting, Shipment


def net(entities, pairs):
    balances = dict.fromkeys(entities, 0)
    for p in pairs:
        balances[p["seller"]] += p["amount_paise"]
        balances[p["buyer"]] -= p["amount_paise"]
    creditors = sorted([(v, k) for k, v in balances.items() if v > 0], reverse=True)
    transfers = []
    for debt, buyer in sorted([(-v, k) for k, v in balances.items() if v < 0], reverse=True):
        while debt:
            credit, seller = creditors[-1]
            amount = min(debt, credit)
            transfers.append({"payer": buyer, "recipient": seller, "amount_paise": amount})
            debt -= amount
            if amount == credit:
                creditors.pop()
            else:
                creditors[-1] = (credit - amount, seller)
    if creditors or len(transfers) > len(entities) - 1:
        raise ValueError("Net balances failed conservation")
    return {"positions_paise": balances, "transfers": transfers}


def _shape(rows):
    return sorted((r.entity_id, r.counterparty, r.account, r.side, r.amount_paise) for r in rows)


def _adjust(rows, evidence, as_of):
    """Propose against exact source legs only. Approval comes from the trusted export."""
    pair = evidence.pair
    a, b, x = pair.seller, pair.buyer, pair.amount_paise
    ref = pair.reference
    if not as_of or a == b:
        return None
    source = [(a, b, "IC_AR", "DR", x), (a, b, "IC_REVENUE", "CR", x)]
    if isinstance(evidence, Shipment):
        if not evidence.shipped <= as_of < evidence.received:
            return None
        diff = x
        debit = "INVENTORY_IN_TRANSIT"
    else:

        def convert(rate):
            return int((rate * evidence.foreign_minor).to_integral_value(rounding=ROUND_HALF_UP))

        if (
            evidence.currency == "INR"
            or evidence.rate_date != as_of
            or convert(evidence.verified_rate) != x
        ):
            return None
        old = convert(evidence.booked_rate)
        source.extend([(b, a, "IC_EXPENSE", "DR", old), (b, a, "IC_AP", "CR", old)])
        diff = x - old
        debit = "IC_EXPENSE"
    if not diff or _shape(rows) != sorted(source):
        return None

    def entry(account, side, amount):
        return Posting(
            reference=ref,
            entity_id=b,
            counterparty=a,
            account=account,
            side=side,
            amount_paise=amount,
        )

    journal = [
        {
            **entry("IC_EXPENSE", "DR" if diff > 0 else "CR", abs(diff)).model_dump(),
            "account": debit,
        },
        entry("IC_AP", "CR" if diff > 0 else "DR", abs(diff)).model_dump(),
    ]
    # Normalize the debit leg for matching. The reversal retains its actual account.
    fixed = [r for r in rows if r.entity_id == a] + [
        entry("IC_EXPENSE", "DR", x),
        entry("IC_AP", "CR", x),
    ]
    return fixed, {
        "reference": ref,
        "kind": evidence.kind,
        "evidence_id": evidence.evidence_id,
        "approved_by": evidence.approved_by,
        "entries": journal,
    }


def _pair(ref, rows):
    ar = next((r for r in rows if r.account == "IC_AR"), None)
    if not ar or ar.entity_id == ar.counterparty:
        return None
    a, b, x = ar.entity_id, ar.counterparty, ar.amount_paise
    if _shape(rows) != sorted(
        [
            (a, b, "IC_AR", "DR", x),
            (a, b, "IC_REVENUE", "CR", x),
            (b, a, "IC_EXPENSE", "DR", x),
            (b, a, "IC_AP", "CR", x),
        ]
    ):
        return None
    return Pair(reference=ref, seller=a, buyer=b, amount_paise=x).model_dump()


def reconcile(entities, postings, adjustments=(), as_of=None, register=None):
    groups = defaultdict(list)
    balances = dict.fromkeys(entities, 0)
    residual = dict.fromkeys(
        ["IC_AR", "IC_AP", "IC_REVENUE", "IC_EXPENSE", "INVENTORY_IN_TRANSIT"], 0
    )
    matched, exceptions, eliminations, journals = [], [], [], []
    evidence = {a.pair.reference: a for a in adjustments}

    def book(row, standalone=True):
        signed = row["amount_paise"] if row["side"] == "DR" else -row["amount_paise"]
        if standalone:
            balances[row["entity_id"]] += signed
        residual[row["account"]] += signed

    for p in postings:
        groups[p.reference].append(p)
        book(p.model_dump())
    if not postings:
        exceptions.append({"reason": "NO_IC_EVIDENCE"})
    expected = {p.reference: p.model_dump() for p in register.transactions} if register else {}
    for ref in sorted(set(groups) | set(evidence) | set(expected)):
        rows = groups[ref]
        item = evidence.get(ref)
        reason = "INTERCOMPANY_MISMATCH"
        if item:
            proposal = _adjust(rows, item, as_of)
            if not proposal:
                reason = "INVALID_ADJUSTMENT_EVIDENCE"
            elif not item.approved_by:
                reason = "CONTROLLER_APPROVAL_REQUIRED"
                journals.append(proposal[1])
            else:
                rows, journal = proposal
                journals.append(journal)
                for entry in journal["entries"]:
                    book(entry)
        pair = _pair(ref, rows)
        if register:
            if ref not in expected:
                reason = "IC_UNREGISTERED"
            elif not groups[ref]:
                reason = "IC_TRANSACTION_MISSING"
            elif pair and pair != expected[ref]:
                reason = "IC_REGISTER_MISMATCH"
        if not pair or reason != "INTERCOMPANY_MISMATCH":
            exceptions.append(
                {
                    "reference": ref,
                    "reason": reason,
                    "observed": [r.model_dump() for r in rows],
                    "expected": expected.get(ref),
                    "next_step": "Controller to reconcile both journals and supporting evidence.",
                }
            )
            continue
        matched.append(pair)
        for row in rows:
            reverse = row.model_dump()
            reverse["side"] = "CR" if row.side == "DR" else "DR"
            if isinstance(item, Shipment) and row.account == "IC_EXPENSE":
                reverse["account"] = "INVENTORY_IN_TRANSIT"
            eliminations.append(reverse)
            book(reverse, False)
    group_delta = sum(residual.values())
    reciprocal = not exceptions
    scope = bool(register and register.as_of == as_of and register.balances.keys() == set(entities))
    if not register:
        exceptions.append(
            {
                "reason": "IC_REGISTER_MISSING",
                "next_step": "Supply the independent transaction and balance register.",
            }
        )
    elif not scope:
        exceptions.append(
            {
                "reason": "IC_SCOPE_MISMATCH",
                "next_step": "Reconcile the entity roster and cutoff with the controller export.",
            }
        )
    totals = {e: {"receivable": 0, "payable": 0} for e in entities}
    for pair in matched:
        totals[pair["seller"]]["receivable"] += pair["amount_paise"]
        totals[pair["buyer"]]["payable"] += pair["amount_paise"]
    differences = {
        e: {"expected": b.model_dump(), "matched": totals.get(e)}
        for e, b in (register.balances.items() if register else ())
        if totals.get(e) != b.model_dump()
    }
    if differences:
        exceptions.append(
            {
                "reason": "IC_BALANCE_MISMATCH",
                "balances": differences,
                "next_step": "Reconcile gross receivables and payables by entity.",
            }
        )
    checks = {
        "scope": scope,
        "transactions": bool(
            register and len(matched) == len(expected) and set(groups) == expected.keys()
        ),
        "balances": bool(scope and not differences),
        "standalone": not any(balances.values()),
        "reciprocal": reciprocal,
        "eliminated": not any(residual.values()),
        "group": group_delta == 0,
    }
    balanced = all(checks.values())
    return {
        "balanced": balanced,
        "checks": checks,
        "register": {
            "entities": len(register.balances),
            "transactions": len(expected),
            "as_of": str(register.as_of) if register.as_of else None,
        }
        if register
        else None,
        "entity_delta_paise": balances,
        "group_delta_paise": group_delta,
        "residual_paise": residual,
        "exceptions": exceptions,
        "matched": matched,
        "eliminations": eliminations,
        "adjustments": journals,
        "netting": net(entities, matched) if balanced else None,
    }
