import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from dayzero.db.payments import PaymentHistory
from dayzero.db.store import initialize, snapshot
from dayzero.guard.payment_guard import PaymentGuard
from dayzero.models import Dataset
from dayzero.pipeline import run
from dayzero.skills.ic_close import reconcile
from evals.phase1 import generate_phase1

LATE = date(2026, 12, 20)


@pytest.fixture
def small():
    return Dataset.model_validate_json(Path("examples/procurement/dataset.json").read_bytes())


@pytest.fixture(scope="module")
def split():
    data, _ = generate_phase1()
    bill = data.invoices[0]
    po = data.orders[0]
    receipts = [r for r in data.receipts if r.po_id == po.po_id]
    assert bill.qty == 4 and [r.accepted for r in receipts] == [2, 2]
    return data.model_copy(
        update={
            "invoices": [bill],
            "orders": [po],
            "receipts": receipts,
            "registrations": data.registrations[:1],
            "history": [],
        }
    )


@pytest.mark.parametrize(
    "field,stamp,reason",
    [
        ("accepted_on", LATE, "QTY_EXCEEDS_RECEIPT"),
        ("accepted_on", None, "QTY_EXCEEDS_RECEIPT"),
        ("acknowledged_on", LATE, "IRP_CUTOFF"),
        ("acknowledged_on", None, "IRP_CUTOFF"),
        ("invoice_date", LATE, "INVOICE_CUTOFF"),
        ("invoice_date", None, "INVOICE_CUTOFF"),
        ("accepted_on", date(2026, 12, 19), None),
        ("acknowledged_on", date(2026, 12, 19), None),
    ],
)
def test_cutoff_forced_pay(split, field, stamp, reason):
    data = split.model_copy(deep=True)
    records = {
        "accepted_on": data.receipts,
        "acknowledged_on": data.registrations,
        "invoice_date": data.invoices,
    }[field]
    records[-1] = records[-1].model_copy(update={field: stamp})
    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db, data)
        decision = PaymentGuard(db).decide(data.invoices[0].invoice_id, proposal="PAY")
        if reason:
            assert reason in decision.reasons
            assert decision.guard_intercepted and decision.decision == "HOLD"
            for table in ("simulated_payments", "line_allocations", "commitments"):
                assert db.execute(f"select count(*) from {table}").fetchone() == (0,)
        else:
            assert decision.decision == "PAY"


def test_explicit_grn_cannot_use_another_receipts_date(small):
    r = small.receipts[1]
    small.receipts[1] = r.model_copy(update={"accepted_on": LATE})
    small.receipts.append(r.model_copy(update={"receipt_id": "other"}))
    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db, small)
        bill = small.invoices[1].invoice_id
        assert snapshot(db, bill).balances[r.po_id].received == r.accepted
        assert PaymentGuard(db).decide(bill, proposal="PAY").reasons == ["GRN_CUTOFF"]


def test_independent_control_register(small):
    def close(reg, entries=None):
        return reconcile(
            small.entities,
            small.postings if entries is None else entries,
            as_of=small.as_of,
            register=reg,
        )

    reg = small.ic_register
    assert close(reg)["balanced"]
    assert not close(None)["balanced"]
    assert not close(reg.model_copy(update={"as_of": LATE}))["checks"]["scope"]
    extra = reg.model_copy(update={"balances": {**reg.balances, "NEW": reg.balances["CN"]}})
    assert not close(extra)["checks"]["scope"]
    changed = reg.model_copy(deep=True)
    changed.balances["CN"] = reg.balances["CN"].model_copy(update={"receivable": 1})
    assert not close(changed)["checks"]["balances"]
    for field, value, reason in [
        ("amount_paise", 1, "IC_REGISTER_MISMATCH"),
        ("reference", "NEW", "IC_UNREGISTERED"),
    ]:
        edited = [row.model_copy(update={field: value}) for row in small.postings]
        result = close(reg, edited)
        assert result["group_delta_paise"] == 0
        assert not result["balanced"] and result["netting"] is None
        assert reason in [exception["reason"] for exception in result["exceptions"]]


def test_payment_retry_in_an_empty_sandbox(split, tmp_path):
    history = tmp_path / "history.sqlite"
    for attempt in ("first", "retry", "renamed", "irn"):
        root = tmp_path / attempt
        root.mkdir()
        data = split.model_copy(deep=True)
        if attempt in {"renamed", "irn"}:
            bill, reg = data.invoices[0], data.registrations[0]
            number = "different" if attempt == "irn" else bill.number.replace("-", "/0")
            irn = bill.irn if attempt == "irn" else "a" * 64
            data.invoices[0] = bill.model_copy(
                update={"invoice_id": attempt, "number": number, "irn": irn}
            )
            data.registrations[0] = reg.model_copy(
                update={"invoice_id": attempt, "verified_irn": irn}
            )
        decisions, _, _ = run(data, root, payment_history=history)
        assert decisions[0].decision == ("PAY" if attempt == "first" else "HOLD")
    with closing(sqlite3.connect(history)) as db:
        assert db.execute("select count(*) from paid").fetchone() == (1,)


def test_conflicting_history_cannot_hide_a_previous_release(tmp_path, split):
    history = tmp_path / "history.sqlite"
    with closing(sqlite3.connect(tmp_path / "first.sqlite")) as db:
        initialize(db, split)
        guard = PaymentGuard(db, PaymentHistory(db, history))
        assert guard.decide(split.invoices[0].invoice_id, proposal="PAY").decision == "PAY"
    changed = split.invoices[0].model_copy(update={"number": "DIFFERENT"})
    with closing(sqlite3.connect(tmp_path / "next.sqlite")) as db:
        initialize(db, split.model_copy(update={"history": [changed]}))
        guard = PaymentGuard(db, PaymentHistory(db, history))
        with pytest.raises(ValueError, match="Conflicting payment history"):
            guard.decide(changed.invoice_id, proposal="PAY")
        assert not db.execute("select * from simulated_payments").fetchall()


def test_shared_history_rolls_back_on_guard_failure(tmp_path, small):
    with closing(sqlite3.connect(tmp_path / "sandbox.sqlite")) as db:
        initialize(db, small)
        guard = PaymentGuard(db, PaymentHistory(db, tmp_path / "history.sqlite"))
        db.execute("""CREATE TRIGGER fail BEFORE INSERT ON audit
                    BEGIN SELECT RAISE(ABORT,'forced audit failure'); END""")
        with pytest.raises(sqlite3.IntegrityError):
            guard.decide("SG-CLEAR", proposal="PAY")
        assert not db.execute("select * from registry.paid").fetchall()
        assert not db.execute("select * from simulated_payments").fetchall()


def test_full_snapshot_cutoff_when_available():
    duckdb = pytest.importorskip("duckdb")
    from dayzero.orders import Orders

    root = Path("output/lenskart-7e61092c81da/2027-01-01")
    if not (root / "close.duckdb").is_file():
        pytest.skip("Local workshop archive not imported")
    summary = json.loads((root / "summary.json").read_text())
    assert summary["totals"]["orders"] == 193584
    assert summary["quarter"]["closed"] == 87307
    orders = Orders(root)
    journal = orders.query("view=drafts")
    assert journal["status"] == "DRAFT" and journal["as_of"] == "2027-01-01"
    assert len(journal["batches"]) == 187
    assert sum(d["net_paise"] for d in journal["batches"]) == 455217485
    assert all(
        d["debit_account"] != d["credit_account"] and d["evidence"] for d in journal["batches"]
    )
    orders.summary["accruals"]["net"] += 1
    with pytest.raises(ValueError, match="does not match"):
        orders.query("view=drafts")
    with duckdb.connect(str(root / "close.duckdb"), read_only=True) as db:
        for table, column in [
            ("orders", "last_bank_date"),
            ("statements", "statement_date"),
            ("movements", "dt"),
            ("legs", "settled"),
            ("lines", "dt"),
        ]:
            assert db.execute(f"select max({column}) from {table}").fetchone()[0] <= date(
                2027, 1, 1
            )
        assert db.execute("""select count(*),count(distinct a.batch),sum(amount_paise)
          from accruals a join settlements s using(batch)
          where s.result='BANK_MISSING' and s.bank_net is null""").fetchone() == (
            187,
            187,
            455217485,
        )


def test_group_ledgers_are_separate_from_matching(small):
    from dayzero.models import AccountBalance, TrialBalance
    from dayzero.skills.ledgers import verify_ledgers

    close = reconcile(small.entities, small.postings, as_of=small.as_of, register=small.ic_register)
    assert close["balanced"]
    assert not verify_ledgers(small, close)["verified"]
    controls = {
        "CN": {"CASH": 200, "EQUITY": -200, "IC_AR": 180000, "IC_REVENUE": -180000},
        "SG": {"CASH": 400, "EQUITY": -400, "IC_AP": -180000, "IC_EXPENSE": 180000},
    }
    small.ic_register.closing_accounts.update(controls)
    for entity, accounts in controls.items():
        small.trial_balances[entity] = TrialBalance(
            as_of=small.as_of,
            accounts={
                k: AccountBalance(opening=0, debits=max(0, v), credits=max(0, -v), closing=v)
                for k, v in accounts.items()
            },
        )
    result = verify_ledgers(small, close)
    assert result["verified"]
    assert result["group_balances_paise"]["CASH"] == 600
    assert result["group_balances_paise"]["IC_AP"] == 0
    # Removing two offsetting accounts still leaves the journal balanced.
    for account in ("CASH", "EQUITY"):
        del small.trial_balances["CN"].accounts[account]
    result = verify_ledgers(small, close)
    assert not result["verified"] and not result["group_balances_paise"]
    assert result["issues"][0]["reason"] == "ACCOUNT_CONTROL_MISMATCH"
