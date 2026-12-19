"""Optional, single-turn Bedrock tool selection. Records and answers stay in the browser."""

import json
import os
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from dayzero.providers import aws
from dayzero.providers.router import Reply, Router


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    workspace: Literal["procurement", "orders"] = "procurement"
    query: str = Field(min_length=1, max_length=240)


TOOLS = {
    "inspect_invoice": (
        "Explain a selected bill, fraud flags or its purchase request, budget, PO and GRN.",
        ("decision", "risk", "match", "screen", "next", "vendor", "purchase"),
    ),
    "find_invoices": (
        (
            "Read a scoped company or vendor summary, list payments or identify budget overruns. "
            "PAY is simulated. Risk flags are leads."
        ),
        (
            "all",
            "PAY",
            "HOLD",
            "ASK",
            "unpaid",
            "risk",
            "duplicate",
            "bank",
            "tax",
            "budget",
            "summary",
        ),
    ),
    "open_view": (
        "Navigate to a requested workspace, invoice map or vendor network.",
        ("review", "uploads", "finance", "close", "map", "network"),
    ),
}
SALES_TOOLS = {
    "inspect_order": (
        "Explain a selected sales order, its reconciliation evidence, or next step.",
        ("decision", "sale", "payment", "refund", "bank", "next"),
    ),
    "find_orders": (
        "Count and list orders by close status, store or shared settlement batch.",
        ("all", "closed", "pending", "exceptions", "batch"),
    ),
    "open_view": (
        "Open a sales workspace, decision tree, relationship map or usage summary.",
        ("leadership", "stores", "orders", "settlements", "finance", "map", "trace", "usage"),
    ),
}


def tool_config(tools):
    return {
        "toolChoice": {"any": {}},
        "tools": [
            {
                "toolSpec": {
                    "name": name,
                    "description": description,
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {"focus": {"type": "string", "enum": list(options)}},
                            "required": ["focus"],
                        }
                    },
                }
            }
            for name, (description, options) in tools.items()
        ],
    }


class Selector:
    name = "bedrock"
    model = aws.MICRO

    def __init__(self, client, sales=False):
        self.tools = SALES_TOOLS if sales else TOOLS
        self.client = client

    def generate(self, prompt):
        # Re-read temporary MFA credentials for each uncached question.
        client = self.client or aws.client(
            "bedrock-runtime", os.getenv("DAYZERO_AWS_PROFILE") or "vision-hack-mfa"
        )
        response = client.converse(
            modelId=self.model,
            system=[
                {
                    "text": "Select one sales tool. Use inspect_order for why, find_orders for lists. IDs are resolved locally."
                    if self.tools is SALES_TOOLS
                    else (
                        "You must invoke one tool. For questions about why the current bill is held "
                        "or paid use inspect_invoice with focus decision. For lists of bills use "
                        "find_invoices. For company totals use find_invoices with focus summary. "
                        "For budget headroom or GRNs use inspect_invoice with focus purchase. "
                        "IDs and company scope are resolved locally. Never invent identifiers."
                    )
                }
            ],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            toolConfig=tool_config(self.tools),
            inferenceConfig={"maxTokens": 80, "temperature": 0.0},
        )
        calls = [c["toolUse"] for c in response["output"]["message"]["content"] if "toolUse" in c]
        plan = None
        if len(calls) == 1 and response["stopReason"] == "tool_use":
            name, args = calls[0]["name"], calls[0]["input"]
            if (
                name in self.tools
                and set(args) == {"focus"}
                and args["focus"] in self.tools[name][1]
            ):
                plan = {"tool": name, "focus": args["focus"]}
        usage = response["usage"]
        return Reply(json.dumps(plan), usage["inputTokens"], usage["outputTokens"])


class Guide:
    """Apply a session sublimit as well as the shared batch and upload budget."""

    def __init__(self, client=None):
        self.router = Router(Selector(client), reserve=Decimal("0.001"), rates=aws.RATES)

        # Cache keys include the role. "Why?" must use the tools of the active workspace.
        self.router.providers["orders"] = Selector(client, sales=True)

    def select(self, query, remaining, *, workspace="procurement"):
        router = self.router
        before = router.spent
        router.limit = min(Decimal("0.01"), before + remaining)
        event = {}

        def capture(step, start, **details):
            event.update(details)

        role = "orders" if workspace == "orders" else "draft"
        plan = router.request(role, query, "guide", capture)
        result = {"plan": plan, "session_usd": float(router.spent - router.reserved)}
        if event.get("error") in {"ExpiredToken", "ExpiredTokenException", "InvalidClientTokenId"}:
            result["session_expired"] = True
            # Only an explicit new question may retry after MFA refresh.
            router.disabled = False
        if router.reserved:
            result["reserved_usd"] = float(router.reserved)
        return result, router.spent - before
