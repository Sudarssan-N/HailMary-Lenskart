"""Validate signed INR trial balances against independent account totals and IC journals."""

from collections import Counter, defaultdict

IC_ACCOUNTS = {"IC_AR", "IC_AP", "IC_REVENUE", "IC_EXPENSE"}


def verify_ledgers(data, close):
    expected = data.ic_register.closing_accounts if data.ic_register else {}
    entities = set(data.entities)
    actual = data.trial_balances
    issues = []

    def flag(reason, entity=None, accounts=()):
        issues.append({"reason": reason, "entity": entity, "accounts": sorted(accounts)})

    if set(expected) != entities:
        flag("ACCOUNT_REGISTER_INCOMPLETE")
    if set(actual) != entities:
        flag("TRIAL_BALANCES_INCOMPLETE")
    if not data.as_of:
        flag("LEDGER_CUTOFF_REQUIRED")
    if not close["balanced"]:
        flag("INTERCOMPANY_UNRESOLVED")

    # Compare to the unadjusted source postings first. Only after this tie-out
    # may approved adjustments and elimination entries affect group totals.
    source = defaultdict(Counter)
    for row in data.postings:
        source[row.entity_id][row.account] += row.amount_paise * (1 if row.side == "DR" else -1)
    group = Counter()
    for entity in sorted(entities & actual.keys()):
        ledger = actual[entity]
        if ledger.as_of != data.as_of:
            flag("LEDGER_CUTOFF_MISMATCH", entity)
        balances = {}
        for account, row in ledger.accounts.items():
            if row.opening + row.debits - row.credits != row.closing:
                flag("ACCOUNT_ROLL_FORWARD", entity, [account])
            balances[account] = row.closing
        if sum(balances.values()) or sum(row.opening for row in ledger.accounts.values()):
            flag("UNBALANCED_TRIAL_BALANCE", entity)
        control = expected.get(entity, {})
        differences = {
            a for a in balances.keys() | control.keys() if balances.get(a) != control.get(a)
        }
        if differences:
            flag("ACCOUNT_CONTROL_MISMATCH", entity, differences)
        mismatch = {a for a in IC_ACCOUNTS if balances.get(a, 0) != source[entity][a]}
        if mismatch:
            flag("IC_LEDGER_MISMATCH", entity, mismatch)
        # The IC extract alone cannot demonstrate full-ledger coverage.
        if not (balances.keys() - IC_ACCOUNTS):
            flag("ONLY_INTERCOMPANY_ACCOUNTS", entity)
        group.update(balances)

    if not issues:
        entries = list(close["eliminations"])
        for journal in close["adjustments"]:
            if journal["approved_by"]:
                entries.extend(journal["entries"])
        for entry in entries:
            group[entry["account"]] += entry["amount_paise"] * (1 if entry["side"] == "DR" else -1)
        if sum(group.values()) or any(group[a] for a in IC_ACCOUNTS):
            flag("GROUP_LEDGER_RESIDUAL")
    return {
        "verified": not issues,
        "entities": len(entities),
        "received": len(entities & actual.keys()),
        "missing": sorted(entities - actual.keys()),
        "unexpected": sorted(actual.keys() - entities),
        "issues": issues,
        "group_balances_paise": dict(sorted(group.items())) if not issues else None,
    }
