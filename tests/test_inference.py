"""Batch AI accounting and the boundary between advisory checks and payment decisions."""

import json
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from dayzero.cli import main
from dayzero.pipeline import run
from dayzero.providers.router import Reply, Router
from evals.phase2 import generate_phase2


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    root = tmp_path_factory.mktemp("documents")
    data, _ = generate_phase2(93, root)
    ids = {"FILE-AMOUNT", "FILE-INJECTION", "FILE-EMAIL", "CASE-FLOW"}
    return data.model_copy(
        update={
            key: [item for item in getattr(data, key) if item.invoice_id in ids]
            for key in ("invoices", "registrations", "documents")
        }
    ), root


def fake_router(generate):
    model = SimpleNamespace(name="bedrock", model="test", generate=generate)
    return Router(
        model,
        model,
        limit=Decimal("0.01"),
        reserve=Decimal("0.001"),
        rates={"test": (Decimal(1), Decimal(2))},
    )


def test_header_and_explanation_costs(files, tmp_path):
    data, root = files
    prompts = []

    def generate(prompt):
        prompts.append(prompt)
        if prompt.startswith("Extract"):
            payload = {"number": "BILL-124", "po": "REF-124", "gross": "999.00"}
        elif prompt.startswith("Order"):
            payload = {"action": "HOLD", "order": [0, 1], "lead": 0}
        else:
            payload = {"accept": True}
        return Reply(json.dumps(payload), 100, 10)

    router = fake_router(generate)
    decisions, _, timing = run(data, tmp_path, document_root=root, router=router, ai_documents=True)
    assert [d.decision for d in decisions] == ["PAY", "HOLD", "HOLD", "HOLD"]
    headers = json.loads((tmp_path / "intake.json").read_text())
    assert headers[0]["ai_headers"]["checks"]["gross"] == {"matches": False, "page": 1}
    assert headers[1]["ai_headers"] == {"status": "quarantined"}
    assert "ai_headers" not in headers[2]
    assert len(prompts) == 4
    assert all("BILL-126" not in p and "frames.example" not in p for p in prompts)
    costs = list(map(json.loads, (tmp_path / "inference.jsonl").read_text().splitlines()))
    assert [row["attempts"] for row in costs] == [0, 2, 0, 2]
    assert sum(row["inference_usd"] for row in costs) == timing["inference_usd"] == 0.00048
    assert timing["provider_usage"]["test"]["tokens_in"] == 400
    assert timing["invoices_with_calls"] == 2


def test_reservations_are_not_billed_tokens(files, tmp_path):
    data, root = files

    def timeout(_):
        raise TimeoutError("private SDK data")

    router = fake_router(timeout)
    decisions, _, timing = run(data, tmp_path, document_root=root, router=router, ai_documents=True)
    assert [d.decision for d in decisions] == ["PAY", "HOLD", "HOLD", "HOLD"]
    assert router.calls == 1 and router.spent == router.reserved == Decimal("0.001")
    assert timing["inference_usd"] == 0 and timing["reserved_usd"] == 0.001
    trace = (tmp_path / "trace.jsonl").read_text()
    assert "private SDK data" not in trace and '"skip_reason": "disabled"' in trace
    assert timing["explanation_routes"]["template_fallback"] == 1


def test_document_advice_requires_opt_in(files, tmp_path, monkeypatch):
    data, root = files
    prompts = []
    router = fake_router(lambda p: prompts.append(p) or Reply("{}", 100, 10))
    run(data, tmp_path, document_root=root, router=router)
    assert len(prompts) == 2 and prompts[0] != prompts[1]
    assert all(p.startswith("Order") and "BILL-" not in p for p in prompts)
    monkeypatch.setattr(sys, "argv", ["dayzero", "--ai-documents"])
    with pytest.raises(SystemExit):
        main()


def test_resume_no_new_batch_calls(files, tmp_path, monkeypatch):
    data, root = files
    run(data, tmp_path, document_root=root)
    (tmp_path / "report.json").write_text(
        '{"timing":{"inference_usd":0.0008,"reserved_usd":0.001}}'
    )

    def unexpected(_):
        raise AssertionError("Resume must not send a prompt")

    monkeypatch.setattr(Router, "aws_only", lambda: fake_router(unexpected))
    launched = []
    monkeypatch.setattr("dayzero.server.serve", lambda *args: launched.append(args))
    monkeypatch.setattr(sys, "argv", ["dayzero", "--resume", str(tmp_path), "--serve", "--aws"])
    assert main() == 0
    assert launched[0][3].spent == Decimal("0.0018") and launched[0][3].calls == 0


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for JS checks")
def test_ui_small_amounts_cached_and_unconfirmed():
    source = Path(__file__).parents[1] / "dayzero" / "review.js"
    subprocess.run(
        ["node", "-"],
        input=source.read_text().partition("const get =")[0]
        + """
const assert = require('node:assert/strict');
const cached = {provider:'bedrock',status:'cached',inference_usd:0};
assert.equal(usd(8.351360712518555e-7),'$0.0000008351');
assert.equal(invoiceUsage([cached]).label,'Cached');
assert.equal(invoiceUsage([{provider:'local'}]).label,'Local');
const fail = invoiceUsage([{provider:'textract',status:'unavailable',inference_usd:0.0015}]);
assert.equal(fail.reserved,0.0015);
assert.equal(fail.cost,0);
assert.equal(fail.failed,true);
const received = {provider:'bedrock',status:'received',tokens:99,inference_usd:0.00000819};
assert.equal(invoiceUsage([received,cached]).label,'$0.00000819');
assert.equal(invoiceUsage([received,cached]).calls,1);
""",
        check=True,
        text=True,
    )
