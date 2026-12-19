"""Constrained explanation drafts. Only validated evidence references reach the renderer."""

import json

TEAMS = {
    "Treasury": ("BANK_", "SENDER_", "FICTITIOUS_", "PROMPT_", "SPLIT_", "APPROVAL_"),
    "Purchasing": ("PR_",),
    "Tax": ("GST", "ITC_", "EINVOICE_", "HSN_", "IRP_", "TAX_"),
    "Receiving": ("GRN_", "QTY_", "PO_BALANCE", "UOM_"),
}


def owner(reason):
    return next(
        (team for team, prefixes in TEAMS.items() if reason.startswith(prefixes)),
        "Accounts payable",
    )


def check_draft(draft, decision):
    if not isinstance(draft, dict) or set(draft) != {"action", "lead", "order"}:
        return False
    order = draft["order"]
    return (
        draft["action"] == decision.decision
        and type(draft["lead"]) is int
        and isinstance(order, list)
        and all(type(n) is int for n in order)
        and sorted(order) == list(range(len(decision.evidence)))
        and order
        and order[0] == draft["lead"]
        and decision.evidence[order[0]].disposition == decision.decision
    )


def explain(decision, router, log):
    if decision.decision == "PAY" or not decision.evidence:
        raise ValueError("Explanation requires an exception")
    facts = [
        {"index": n, "reason": f.reason, "severity": f.disposition}
        for n, f in enumerate(decision.evidence)
    ]
    draft = {"action": decision.decision, "lead": 0, "order": list(range(len(facts)))}
    route = "template"
    fallback = None
    if router.enabled and len(facts) > 1:
        route = "template_fallback"
        fallback = "invalid_or_unavailable_draft"
        prompt = (
            "Order exception reasons by financial risk. Preserve action and put a reason of that "
            "severity first. Return exactly one JSON object with keys action (original decision string), lead (integer), order (array of integer indexes). No markdown. Lead is the first integer index "
            "and order includes every index exactly once. Data: "
            + json.dumps({"action": decision.decision, "facts": facts})
        )
        for attempt in range(2):
            # Retry once with a distinct prompt after a malformed or rejected ranking.
            suffix = (
                " Recheck all indexes. Prioritize bank changes and preserve every risk."
                if attempt
                else ""
            )
            candidate = router.request("draft", prompt + suffix, decision.invoice_id, log)
            if not check_draft(candidate, decision):
                fallback = "invalid_or_unavailable_draft"
                if router.disabled or (
                    candidate is None and router.spent + router.reserve > router.limit
                ):
                    break
                continue
            fallback = "unconfirmed_or_unavailable_review"
            verdict = router.request(
                "verify",
                "Is the priority order consistent with the facts, without softening "
                "the decision or omitting a risk? Return only JSON with boolean key accept. "
                + json.dumps({"action": decision.decision, "facts": facts, "candidate": candidate}),
                decision.invoice_id,
                log,
            )
            if verdict and set(verdict) == {"accept"} and verdict["accept"] is True:
                draft = candidate
                fallback = None
                route = "bedrock_dual_model" if router.dual_bedrock else "cross_checked"
                break
            if verdict is None:
                break
    if not check_draft(draft, decision):
        raise ValueError("Ungrounded explanation")
    lead = decision.evidence[draft["lead"]]
    treasury = next((f for f in decision.evidence if owner(f.reason) == "Treasury"), None)
    return {
        "invoice_id": decision.invoice_id,
        "decision": decision.decision,
        "owner": owner((treasury or lead).reason),
        "risk_tier": 3 if treasury else 2 if decision.decision == "HOLD" else 1,
        "next_step": (treasury or lead).next_step,
        "order": draft["order"],
        "route": route,
        "fallback": fallback,
        "verified": True,
    }
