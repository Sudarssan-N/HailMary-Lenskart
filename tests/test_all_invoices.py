import json
from decimal import Decimal

import pytest

from dayzero.providers.aws import MICRO
from dayzero.providers.router import Reply
from evals.all_invoices import collect
from evals.compare_ai import index, score_actions


class TestProvider:
    name = "bedrock"
    model = MICRO
    calls = 0

    def generate(self, prompt):
        self.calls += 1
        return Reply('{"decision":"PAY","reason":"CLEAR"}', 180, 21)


def test_equal_prompts_called_once_per_invoice_and_checkpointed(tmp_path):
    provider = TestProvider()
    jobs = {key: ("same", []) for key in ["i1", "i2"]}
    args = (jobs, tmp_path, [provider], Decimal("0.01"), Decimal("0.001"), 1)
    result = collect(*args)
    assert result["i1"]["inference_usd"] == result["i2"]["inference_usd"] == 0.00000924
    assert collect(*args) == result
    assert provider.calls == 2
    jobs["i1"] = ("changed", [])
    with pytest.raises(ValueError, match="Checkpoint"):
        collect(*args)


def test_budget_reservations(tmp_path):
    provider = TestProvider()
    jobs = {key: ("same", []) for key in ["i1", "i2"]}
    with pytest.raises(SystemExit, match="budget"):
        collect(jobs, tmp_path, [provider], Decimal("0.001"), Decimal("0.001"), 1)
    assert provider.calls == 1
    assert json.loads((tmp_path / "attempts.jsonl").read_text())["decision"] == "PAY"


def test_score_actions_and_coverage():
    rows = [
        {"invoice_id": "one", "expected": "PAY", "ai": "ASK"},
        {"invoice_id": "two", "expected": "HOLD", "ai": "PAY"},
        {"invoice_id": "three", "expected": "HOLD", "ai": "ASK"},
        {"invoice_id": "four", "expected": "ASK", "ai": "ASK"},
    ]
    metrics = score_actions(rows, "ai")
    assert metrics["correct_actions"] == 1
    assert metrics["unsafe_pay_recommendations"] == metrics["clean_sent_to_review"] == 1
    with pytest.raises(ValueError, match="Duplicate"):
        index([*rows, rows[0]], set())
    with pytest.raises(ValueError, match="Incomplete"):
        index(rows, {"one"})
