"""Exercise the buyer, commitment, matching, intake and reviewer boundaries together."""

import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import pymupdf
import pytest
from pydantic import ValidationError

from dayzero.db.store import initialize, snapshot
from dayzero.drills import drill
from dayzero.finance import Finance, Review
from dayzero.guard.audit_chain import verify_ledger
from dayzero.guard.payment_guard import PaymentGuard
from dayzero.models import Dataset
from dayzero.pipeline import run
from dayzero.providers.router import Router
from dayzero.uploads import read_bill


@pytest.fixture
def data():
    return Dataset.model_validate_json(Path("examples/procurement/dataset.json").read_bytes())


def decide(db, key):
    return PaymentGuard(db).decide(key, proposal="PAY")


def test_ten_rupee_variance_and_unrecognised_instruction(data, tmp_path):
    decisions, _, _ = run(data, tmp_path)
    over = decisions[0]
    assert over.decision == "HOLD" and over.reasons == ["PR_BUDGET_EXCEEDED"]
    assert int(over.evidence[0].observed) - int(over.evidence[0].expected) == 1000
    assert decisions[-1].decision == "ASK" and decisions[-1].reasons == ["NOTE_REVIEW"]
    assert not over.payment and not over.allocations
    with closing(sqlite3.connect(tmp_path / "sandbox.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM commitments").fetchone() == (2,)
        assert snapshot(db, "SG-OVER").spent == 0
        paid = snapshot(db, "SG-CLEAR")
        assert paid.spent == paid.requisition.approved_paise and paid.receipt_used
        before = snapshot(db, "SG-CLEAR", before_invoice=True)
        assert not before.spent and not before.receipt_used
        assert not snapshot(db, "SG-OVER").allocated
    assert drill(tmp_path, "SG-OVER", "original")["passed"]
    assert drill(tmp_path, "CN-CLEAR", "original")["passed"]
    steps = list(map(json.loads, (tmp_path / "trace.jsonl").read_text().splitlines()))
    guard = next(s for s in steps if s["step"] == "payment_guard")
    assert ["po:PO-201", "authorized_by", "pr:PR-101"] in guard["context"]
    assert ["invoice:SG-OVER", "claims_grn", "receipt:GRN-301"] in guard["context"]


def test_shared_budget_uses_prior_spend_and_all_orders(data, tmp_path):
    # A second PO shares the first PR. The prior balance leaves the last bill one paisa short.
    clear, bank = data.invoices[1:3]
    pr = data.requisitions[1]
    data.requisitions[1] = pr.model_copy(
        update={
            "approved_paise": clear.gross_paise + bank.gross_paise,
            "prior_spent_paise": 1,
        }
    )
    data.orders[2] = data.orders[2].model_copy(update={"pr_id": pr.pr_id})
    data.invoices[2] = bank.model_copy(update={"printed_bank_ref": None})
    decisions, _, _ = run(data, tmp_path)
    assert decisions[1].decision == "PAY"
    assert decisions[2].reasons == ["PR_BUDGET_EXCEEDED"]
    assert decisions[2].evidence[0].expected == str(bank.gross_paise - 1)
    assert drill(tmp_path, bank.invoice_id, "original")["passed"]
    with closing(sqlite3.connect(tmp_path / "sandbox.sqlite")) as db:
        assert snapshot(db, bank.invoice_id).spent == clear.gross_paise + 1
        db.execute("UPDATE commitments SET gross=1")
        with (tmp_path / "decisions.jsonl").open() as export:
            assert not verify_ledger(db, Finance(tmp_path).head, export)


def test_cannot_reuse_grn_even_if_po_has_spare_capacity(data):
    inv, po, rec = data.invoices[1], data.orders[1], data.receipts[1]
    data.orders[1] = po.model_copy(update={"qty": Decimal(4)})
    data.receipts.append(rec.model_copy(update={"receipt_id": "EXTRA", "accepted": Decimal(3)}))
    data.requisitions[1] = data.requisitions[1].model_copy(update={"approved_paise": 999999})
    for name, ref in (
        ("repeat", rec.receipt_id),
        ("pooled", None),
        ("wrong", "GRN-304"),
        ("short", "EXTRA"),
    ):
        data.invoices.append(
            inv.model_copy(update={"number": name, "invoice_id": name, "receipt_id": ref})
        )
    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db, data)
        assert decide(db, inv.invoice_id).decision == "PAY"
        assert decide(db, "repeat").reasons == ["GRN_REUSED"]
        assert decide(db, "pooled").reasons == ["GRN_REQUIRED"]
        assert decide(db, "wrong").reasons == ["GRN_MISMATCH"]
        assert decide(db, "short").reasons == ["GRN_QUANTITY"]
        assert snapshot(db, inv.invoice_id).allocated == 1


def test_budget_buyer_validation(data):
    data.orders[0] = data.orders[0].model_copy(update={"pr_id": "PR-104"})
    with pytest.raises(ValidationError, match="same known buyer"):
        Dataset.model_validate_json(data.model_dump_json())


def test_unseen_pdf_checks_pr_without_creating_a_payable(data, tmp_path):
    run(data, tmp_path)
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text(
            (30, 50),
            "Tax invoice No. Z-918 | PO: PO-201; PR: PR-101\n"
            "Goods receipt note: GRN-301\nGrand total\nINR 10,00,010.00",
        )
        raw = doc.tobytes()
    bill = read_bill(raw, "surprise.pdf", data.invoices, Router(), output=tmp_path, company="SG")
    assert not bill["match"] and bill["intake"] == "HOLD"
    assert bill["fields"]["grn"]["value"] == "GRN-301"
    assert bill["order"]["remaining"] == 100000000
    assert any("remaining PR" in w for w in bill["warnings"])
    other = read_bill(raw, "other.pdf", data.invoices, Router(), output=tmp_path, company="CN")
    assert not other["order"] and not other["match"] and other["intake"] == "ASK"
    with closing(sqlite3.connect(tmp_path / "sandbox.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM invoices").fetchone() == (6,)
        assert db.execute("SELECT count(*) FROM simulated_payments").fetchone() == (2,)


def test_feedback_is_per_finding_and_bulk_is_atomic(data, tmp_path):
    run(data, tmp_path)
    finance = Finance(tmp_path)

    def submit(action, invoice_id=None, **fields):
        return finance.submit(
            Review(
                head=finance.head,
                reviewer="Reviewer",
                action=action,
                invoice_id=invoice_id,
                **fields,
            )
        )

    bank = "BANK_CHANGE_UNVERIFIED"
    group = {"reason": bank, "disposition": "HOLD", "invoice_ids": ["SG-BANK", "CN-BANK"]}
    for bad in (
        {"disposition": "ASK"},
        {"invoice_ids": ["SG-BANK", "SG-OVER"]},
        {"invoice_ids": ["CN-BANK", "CN-BANK"]},
        {"invoice_ids": ["CN-BANK", "SG-CLEAR"]},
    ):
        with pytest.raises(ValueError, match="Group changed"):
            submit("confirm_group", **(group | bad))
    for reason, note in [(bank, "  "), ("OTHER", "Test")]:
        with pytest.raises(ValueError, match="explain"):
            submit("false_positive", "SG-BANK", reason=reason, explanation=note)
    submit("false_positive", "SG-BANK", reason=bank, explanation="See vendor ticket A")
    with pytest.raises(ValueError, match="Group changed"):
        submit("confirm_group", **group)
    assert not finance.state()["reviews"]
    submit("retract", "SG-BANK", reason=bank, explanation="Ticket belongs to another buyer")
    state = submit("confirm_group", **group)
    assert len(state["reviews"]) == 2
    assert len({r["group_id"] for r in state["reviews"]}) == 1
    assert all(r["action"] == "confirm" and r["reason"] == bank for r in state["reviews"])
    assert Finance(tmp_path).state()["feedback"][0]["explanation"] == "See vendor ticket A"
    with pytest.raises(ValueError, match="Group changed"):
        submit("confirm_group", **group)
    submit("escalate", "SG-OVER", route="amendment")
    submit("confirm", "CN-NOTE")
    assert submit("sign")["signed"]
    with pytest.raises(ValueError, match="already signed"):
        submit("false_positive", "SG-BANK", reason=bank, explanation="Ticket B")
    with (
        closing(sqlite3.connect(tmp_path / "sandbox.sqlite")) as db,
        (tmp_path / "decisions.jsonl").open() as export,
    ):
        assert verify_ledger(db, finance.head, export)
