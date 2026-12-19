"""Credential-free tests of the AWS-only path."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from dayzero.providers import aws
from dayzero.providers.router import Router
from dayzero.skills.intake_quarantine import inspect
from evals.phase2 import generate_phase2


def silent(*args, **kwargs):
    pass


def stub(monkeypatch, textract, bedrock=None):
    monkeypatch.delenv("DAYZERO_AWS_PROFILE", raising=False)
    monkeypatch.delenv("DAYZERO_BUDGET_USD", raising=False)

    def factory(name, profile):
        assert profile == "vision-hack-mfa"
        return {"bedrock-runtime": bedrock, "textract": textract}[name]

    monkeypatch.setattr(aws, "client", factory)
    return Router.aws_only()


def test_textract_coordinates_and_price(monkeypatch):
    def detect(Document):
        assert Document == {"Bytes": b"scan"}
        return {
            "Blocks": [
                {"BlockType": "WORD"},
                {
                    "BlockType": "LINE",
                    "Text": "PO: REF-125",
                    "Geometry": {
                        "BoundingBox": {"Left": 0.1, "Width": 0.4, "Top": 0.2, "Height": 0.5}
                    },
                    "Confidence": 98.567,
                },
            ]
        }

    router = stub(monkeypatch, SimpleNamespace(detect_document_text=detect))
    lines = router.ocr(b"scan", 1000, 500, 1, invoice_id="inv", log=silent)
    assert lines == [("PO: REF-125", [100, 100, 500, 350], "textract", 98.57)]
    assert router.calls == 1 and router.spent == Decimal("0.0015")
    router.limit = router.spent
    assert router.ocr(b"scan", 1000, 500, 2, invoice_id="inv", log=silent) is None
    assert router.calls == 1


def test_textract_scan_never_authorizes_payment(monkeypatch, tmp_path):
    data, _ = generate_phase2(42, tmp_path)
    doc = next(d for d in data.documents if d.invoice_id == "FILE-SCAN")
    inv = next(i for i in data.invoices if i.invoice_id == doc.invoice_id)
    vendor = next(v for v in data.vendors if v.vendor_id == inv.vendor_id)

    def read(*args):
        return [
            (line, [1, 2, 3, 4], "textract", 100.0)
            for line in [f"Invoice: {inv.number}", f"PO: {inv.po_id}", "Total: INR 590.00"]
        ]

    summary, issues = inspect(tmp_path, doc, inv, vendor, read)
    assert summary["methods"] == ["textract"]
    assert issues[0].reason == "DOCUMENT_REVIEW"

    def fail(Document):
        raise TimeoutError("sensitive")

    router = stub(monkeypatch, SimpleNamespace(detect_document_text=fail))
    monkeypatch.setattr(
        "dayzero.skills.intake_quarantine._ocr", lambda image: [("no data", [], "ocr")]
    )

    def fallback(*args):
        return router.ocr(*args, invoice_id=inv.invoice_id, log=silent)

    summary, issues = inspect(tmp_path, doc, inv, vendor, fallback)
    assert summary["methods"] == ["ocr"]
    assert issues and router.ocr_disabled


def test_fenced_reply_cache_and_per_model_rates(monkeypatch):
    calls = []

    def converse(**kwargs):
        calls.append(kwargs["modelId"])
        return {
            "output": {"message": {"content": [{"text": '```json\n{"accept":true}\n```'}]}},
            "usage": {"inputTokens": 100, "outputTokens": 10},
        }

    router = stub(monkeypatch, object(), SimpleNamespace(converse=converse))
    for role in ("draft", "verify", "verify"):
        assert router.request(role, "same", role, silent) == {"accept": True}
    assert calls == [aws.MICRO, aws.LITE]
    assert router.events["bedrock_cached"] == 1
    assert router.spent == Decimal("0.00001330")


@pytest.mark.parametrize("value", ["nan", "0", "-0.01", "broken"])
def test_invalid_aws_budget(monkeypatch, value):
    monkeypatch.setenv("DAYZERO_BUDGET_USD", value)
    with pytest.raises(ValueError, match="BUDGET"):
        Router.aws_only()
