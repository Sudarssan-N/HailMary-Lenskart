import json
import shutil
import sqlite3
from contextlib import closing
from decimal import Decimal
from types import SimpleNamespace

import pytest

from dayzero.db.store import initialize
from dayzero.guard.payment_guard import PaymentGuard
from dayzero.models import Decision, Document
from dayzero.policy import finding
from dayzero.providers.router import Bedrock, Reply, Router, Vertex
from dayzero.skills.explainer_verifier import explain
from dayzero.skills.ic_close import reconcile
from dayzero.skills.intake_quarantine import inspect, process_batch
from evals.phase2 import generate_phase2


@pytest.fixture(scope="module")
def batch(tmp_path_factory):
    root = tmp_path_factory.mktemp("inbox")
    data, truth = generate_phase2(192, root)
    return data, truth, root


def silent(*args, **kwargs):
    pass


def test_reciprocal_adjustments_netting_and_reversal(batch):
    data, truth, _ = batch
    result = reconcile(data.entities, data.postings, data.adjustments, data.as_of, data.ic_register)
    assert result["balanced"] and all(result["checks"].values())
    assert len(result["matched"]) == 300
    assert result["adjustments"][1]["entries"][0]["amount_paise"] == 50000
    assert result["adjustments"][0]["entries"][0]["account"] == "INVENTORY_IN_TRANSIT"
    balances = dict.fromkeys(data.entities, 0)
    for pair in truth.pairs:
        balances[pair.seller] += pair.amount_paise
        balances[pair.buyer] -= pair.amount_paise
    assert result["netting"]["positions_paise"] == balances
    assert len(result["netting"]["transfers"]) <= 34
    for wire in result["netting"]["transfers"]:
        balances[wire["payer"]] += wire["amount_paise"]
        balances[wire["recipient"]] -= wire["amount_paise"]
    assert not any(balances.values())


@pytest.mark.parametrize(
    "which,change",
    [
        (0, {"approved_by": None}),
        (1, {"approved_by": None}),
        (1, {"verified_rate": Decimal("84.26")}),
        (1, {"booked_rate": Decimal("84.1999")}),
    ],
)
def test_unverified_adjustment_prevents_settlement(batch, which, change):
    data, _, _ = batch
    items = list(data.adjustments)
    items[which] = items[which].model_copy(update=change)
    result = reconcile(data.entities, data.postings, items, data.as_of, data.ic_register)
    assert not result["balanced"] and result["netting"] is None
    assert len(result["matched"]) == 299
    assert result["exceptions"][0]["reference"] == items[which].pair.reference


def test_post_cutoff_shipment_cannot_be_accrued(batch):
    data, _, _ = batch
    ship, fx = data.adjustments
    ship = ship.model_copy(update={"shipped": ship.received})
    result = reconcile(data.entities, data.postings, [ship, fx], data.as_of, data.ic_register)
    assert not result["balanced"]
    assert result["exceptions"][0]["reason"] == "INVALID_ADJUSTMENT_EVIDENCE"


def test_inbox_before_guard_and_ocr(batch):
    data, _, root = batch
    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db, data)
        records = process_batch(db, data, root, silent)
        assert len(records) == 5
        if shutil.which("tesseract"):
            assert records[2]["methods"] == ["ocr"]
            assert any(s["value"] == 59000 and s["bbox"] for s in records[2]["spans"])
        guard = PaymentGuard(db)
        for name, action in [
            ("DIGITAL", "PAY"),
            ("AMOUNT", "HOLD"),
            ("SCAN", "ASK"),
            ("INJECTION", "HOLD"),
            ("EMAIL", "HOLD"),
        ]:
            result = guard.decide("FILE-" + name, proposal="PAY")
            assert result.decision == action
            assert bool(result.payment) == (action == "PAY")
        assert "BANK_CHANGE_UNVERIFIED" in result.reasons
        assert "SENDER_MISMATCH" in result.reasons


def test_bank_change_holds_earlier_invoice(batch):
    data, _, root = batch
    early, late = data.invoices[-5], data.invoices[-1]
    late = late.model_copy(update={"vendor_id": early.vendor_id})
    bundle = data.model_copy(
        update={
            "invoices": [early, late],
            "registrations": [data.registrations[-5], data.registrations[-1]],
            "documents": [data.documents[-5], data.documents[-1]],
        }
    )
    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db, bundle)
        process_batch(db, bundle, root, silent)
        result = PaymentGuard(db).decide(early.invoice_id, proposal="PAY")
        assert result.reasons == ["BANK_CHANGE_UNVERIFIED"] and result.payment is None


def test_unprocessed_file_fails_closed(batch):
    data, _, _ = batch
    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db, data)
        result = PaymentGuard(db).decide("FILE-DIGITAL", proposal="PAY")
        assert result.reasons == ["DOCUMENT_PENDING"] and not result.payment


@pytest.mark.parametrize("name", ["absent.pdf", "../outside.pdf", "bad.pdf", "linked.pdf"])
def test_untrusted_paths_and_unreadable_document(batch, tmp_path, name):
    data, _, _ = batch
    (tmp_path / "bad.pdf").write_bytes(b"broken")
    (tmp_path / "linked.pdf").symlink_to(tmp_path / "bad.pdf")
    inv = data.invoices[-5]
    _, issues = inspect(tmp_path, Document(invoice_id=inv.invoice_id, filename=name), inv, None)
    assert issues[0].reason == "DOCUMENT_UNREADABLE"


class FakeProvider:
    model = "test"

    def __init__(self, name, payload):
        self.name = name
        self.payload = payload

    def generate(self, prompt):
        assert "sensitive" not in prompt
        if self.payload is None:
            raise TimeoutError
        return Reply(json.dumps(self.payload), 100, 20)


def attempt(draft, verdict, limit="1"):
    decision = Decision(
        invoice_id="sensitive-id",
        decision="HOLD",
        guard_intercepted=False,
        payment=None,
        reasons=["BANK_CHANGE_UNVERIFIED", "GST_RATE_MISMATCH"],
        evidence=[
            finding(code, "sensitive-ref", "sensitive-value", "approved", "Check evidence")
            for code in ["BANK_CHANGE_UNVERIFIED", "GST_RATE_MISMATCH"]
        ],
    )
    router = Router(
        FakeProvider("bedrock", draft),
        FakeProvider("vertex", verdict),
        limit=Decimal(limit),
        reserve=Decimal(".01"),
        rates={"bedrock": (1, 2), "vertex": (1, 2)},
    )
    return explain(decision, router, silent), router


GOOD = {"action": "HOLD", "lead": 1, "order": [1, 0]}


def test_verifier_checks_every_evidence_reference():
    card, router = attempt(GOOD, {"accept": True})
    assert card["route"] == "cross_checked" and card["order"] == [1, 0]
    assert router.calls == 2 and router.spent == Decimal("0.00028")


@pytest.mark.parametrize(
    "payload,verdict",
    [
        (None, None),
        (GOOD, {"accept": False}),
        ({**GOOD, "action": "PAY"}, {"accept": True}),
        ({**GOOD, "order": [1, 1]}, None),
        ({**GOOD, "order": [1]}, None),
        ({**GOOD, "new_bank": "bad"}, None),
        ({**GOOD, "lead": True}, None),
        (GOOD, {"accept": "yes"}),
    ],
)
def test_fallback_on_bad_draft_or_rejected_verification(payload, verdict):
    card, _ = attempt(payload, verdict)
    assert card["route"] == "template_fallback" and card["order"] == [0, 1]
    assert card["decision"] == "HOLD"


def test_budget_prevents_cloud_request():
    card, router = attempt(GOOD, {"accept": True}, limit="0.001")
    assert router.calls == 0 and card["route"] == "template_fallback"


def test_provider_adapters_without_credentials():
    bedrock = Bedrock("demo")
    bedrock.client = SimpleNamespace(
        converse=lambda **kw: {
            "output": {"message": {"content": [{"text": "draft"}]}},
            "usage": {"inputTokens": 120, "outputTokens": 24},
        }
    )
    assert bedrock.generate("request") == Reply("draft", 120, 24)
    vertex = Vertex("demo", "local", "local")
    vertex.client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **kw: SimpleNamespace(
                text="answer",
                usage_metadata=SimpleNamespace(prompt_token_count=100, total_token_count=155),
            )
        )
    )
    assert vertex.generate("request") == Reply("answer", 100, 55)


def test_digital_header_does_not_clear_unknown_text(batch, tmp_path):
    import pymupdf

    data, _, root = batch
    with pymupdf.open(root / "digital.pdf") as doc:
        doc[0].insert_text((30, 220), "Unreviewed routing instructions")
        doc.save(tmp_path / "extra.pdf")
    inv = data.invoices[-5]
    _, issues = inspect(
        tmp_path, Document(invoice_id=inv.invoice_id, filename="extra.pdf"), inv, data.vendors[-5]
    )
    assert issues[0].reason == "DOCUMENT_REVIEW" and issues[0].disposition == "ASK"
