"""Optional, single-turn Bedrock tool selection. Records and answers stay in the browser."""

import json
import os
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from dayzero.providers import aws
from dayzero.providers.router import Reply, Router


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=240)


TOOLS = {
    "inspect_invoice": (
        "Explain a specific or currently selected bill, including payment and fraud questions.",
        ("decision", "risk", "match", "screen", "next", "vendor"),
    ),
    "find_invoices": (
        "List invoices for a vendor or across the batch. PAY is simulated. Risk flags are leads.",
        ("all", "PAY", "HOLD", "ASK", "unpaid", "risk", "duplicate", "bank", "tax"),
    ),
    "open_view": (
        "Navigate to a requested workspace, invoice map or vendor network.",
        ("review", "uploads", "finance", "close", "orders", "map", "network"),
    ),
}
TOOL_CONFIG = {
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
        for name, (description, options) in TOOLS.items()
    ],
}


class Selector:
    name = "bedrock"
    model = aws.MICRO

    def __init__(self, client):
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
                    "text": (
                        "You must invoke one tool. For questions about why the current bill is held "
                        "or paid use inspect_invoice with focus decision. For lists of bills use "
                        "find_invoices. Do not ask for invoice details. IDs are handled locally."
                    )
                }
            ],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            toolConfig=TOOL_CONFIG,
            inferenceConfig={"maxTokens": 80, "temperature": 0.0},
        )
        calls = [c["toolUse"] for c in response["output"]["message"]["content"] if "toolUse" in c]
        plan = None
        if len(calls) == 1 and response["stopReason"] == "tool_use":
            name, args = calls[0]["name"], calls[0]["input"]
            if name in TOOLS and set(args) == {"focus"} and args["focus"] in TOOLS[name][1]:
                plan = {"tool": name, "focus": args["focus"]}
        usage = response["usage"]
        return Reply(json.dumps(plan), usage["inputTokens"], usage["outputTokens"])


class Guide:
    """Apply a session sublimit as well as the shared batch and upload budget."""

    def __init__(self, client=None):
        self.router = Router(Selector(client), reserve=Decimal("0.001"), rates=aws.RATES)

    def select(self, query, remaining):
        router = self.router
        before = router.spent
        router.limit = min(Decimal("0.01"), before + remaining)
        event = {}

        def capture(step, start, **details):
            event.update(details)

        plan = router.request("draft", query, "guide", capture)
        result = {"plan": plan, "session_usd": float(router.spent - router.reserved)}
        if event.get("error") in {"ExpiredToken", "ExpiredTokenException", "InvalidClientTokenId"}:
            result["session_expired"] = True
            # Only an explicit new question may retry after MFA refresh.
            router.disabled = False
        if router.reserved:
            result["reserved_usd"] = float(router.reserved)
        return result, router.spent - before
