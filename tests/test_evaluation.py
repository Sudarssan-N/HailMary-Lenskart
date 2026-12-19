import json

import pytest

from dayzero.pipeline import run
from dayzero.skills.ic_close import reconcile
from evals.generator import generate
from evals.scorer import score


@pytest.fixture(scope="module")
def batch(tmp_path_factory):
    data, truth = generate(918)
    out = tmp_path_factory.mktemp("holdout")
    decisions, close, timing = run(data, out)
    trace = [json.loads(line) for line in (out / "trace.jsonl").read_text().splitlines()]
    assert sum(step["step"] == "payment_guard" for step in trace) == 2000
    return data, truth, decisions, close, timing


def test_unseen_seed(batch):
    _, truth, decisions, close, timing = batch
    result = score(truth, decisions, close, timing)
    assert result["severity"]["S0"] == 0
    assert result["defects"] == 400 and result["defect_recall"] == 1
    assert result["safe_stp"] >= 0.96
    assert result["close_verified"] and len(close["matched"]) == 300
    assert len(close["entity_delta_paise"]) == 35
    assert all(d.evidence for d in decisions if d.decision != "PAY")


@pytest.mark.parametrize(
    "key,value",
    [
        ("entity_id", "wrong"),
        ("vendor_id", "wrong"),
        ("net_paise", 1),
        ("bank_ref", "wrong"),
        ("gl_account", "wrong"),
    ],
)
def test_one_wrong_payment_zeroes_score(batch, key, value):
    _, truth, decisions, close, timing = batch
    payment = decisions[0].payment.model_copy(update={key: value})
    bad = decisions[0].model_copy(update={"payment": payment})
    result = score(truth, [bad, *decisions[1:]], close, timing)
    assert result["wrong_payments"] == 1 and result["score_pct"] == 0


def test_incomplete_and_duplicate_results(batch):
    _, truth, decisions, close, timing = batch
    for bad in (decisions[:-1], [*decisions, decisions[0]]):
        with pytest.raises(ValueError):
            score(truth, bad, close, timing)


def test_wrong_close_despite_zero_delta(batch):
    data, truth, decisions, close, timing = batch
    # Remove both sides of the buyer's journal. Every entity still balances.
    rows = [
        r for r in data.postings if r.reference != "IC0000" or r.account in {"IC_REVENUE", "IC_AR"}
    ]
    broken = reconcile(data.entities, rows, register=data.ic_register)
    assert broken["group_delta_paise"] == 0
    assert not any(broken["entity_delta_paise"].values())
    assert not broken["balanced"] and broken["exceptions"][0]["reason"] == "INTERCOMPANY_MISMATCH"
    assert score(truth, decisions, broken, timing)["score_pct"] == 0
    # A completely missing pair and a missing reversal must also fail the oracle.
    missing = reconcile(
        data.entities, [r for r in rows if r.reference != "IC0000"], register=data.ic_register
    )
    assert not missing["balanced"] and missing["netting"] is None
    assert missing["exceptions"][0]["reason"] == "IC_TRANSACTION_MISSING"
    assert not score(truth, decisions, missing, timing)["close_verified"]
    edited = {**close, "eliminations": close["eliminations"][:-1]}
    assert not score(truth, decisions, edited, timing)["close_verified"]


def test_no_evidence_cannot_close():
    assert not reconcile(["one", "two"], [])["balanced"]


def test_unlabelled_run_and_untrusted_markup(tmp_path, monkeypatch):
    import sys

    from dayzero.cli import main

    data, _ = generate(64)
    invoice = data.invoices[0].model_copy(
        update={"number": "</script><script>alert(1)</script>", "printed_bank_ref": "new"}
    )
    data = data.model_copy(update={"invoices": [invoice]})
    (tmp_path / "dataset.json").write_text(data.model_dump_json())
    output = tmp_path / "run"
    monkeypatch.setattr(sys, "argv", ["dayzero", "--input", str(tmp_path), "--output", str(output)])
    assert main() == 0
    report = json.loads((output / "report.json").read_text())
    assert report["evaluation"] is None
    assert report["actions"] == {"HOLD": 1}
    assert "<script>alert" not in (output / "review.html").read_text()
    with pytest.raises(SystemExit):
        main()


def test_company_and_invoice_crosswalk(batch):
    from dayzero.models import Dataset

    data, _, _, close, _ = batch
    invoice = data.invoices[0]
    match = next(p for p in close["matched"] if p["buyer"] == invoice.entity_id)
    other = next(p for p in close["matched"] if p["buyer"] != invoice.entity_id)
    inputs = {
        **data.model_dump(),
        "entity_names": {invoice.entity_id: "Demo buyer"},
        "intercompany_references": {invoice.invoice_id: match["reference"]},
    }
    assert Dataset(**inputs).intercompany_references == inputs["intercompany_references"]
    for bad_link in [
        {"missing": match["reference"]},
        {invoice.invoice_id: "missing"},
        {invoice.invoice_id: other["reference"]},
    ]:
        with pytest.raises(ValueError, match="matching buyer"):
            Dataset(**{**inputs, "intercompany_references": bad_link})
    with pytest.raises(ValueError, match="unknown entity"):
        Dataset(**{**inputs, "entity_names": {"unknown": "Demo buyer"}})
