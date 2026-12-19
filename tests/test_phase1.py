import sqlite3
from datetime import date
from decimal import Decimal
from io import StringIO

import pytest

from dayzero import allocation
from dayzero.db.store import initialize, snapshot
from dayzero.graph.context_graph import explain
from dayzero.guard.audit_chain import verify_chain, verify_ledger
from dayzero.guard.payment_guard import PaymentGuard
from dayzero.models import Dataset
from evals.phase1 import SCENARIOS, generate_phase1


@pytest.fixture(scope="module")
def challenges():
    data, _ = generate_phase1(507)
    small = data.model_copy(
        update={
            "invoices": [i for i in data.invoices if i.invoice_id.startswith("CASE-")],
            "vendors": [v for v in data.vendors if v.vendor_id.startswith("EXT")],
            "orders": [p for p in data.orders if p.po_id.startswith("CASE-")],
            "receipts": [r for r in data.receipts if r.po_id.startswith("CASE-")],
            "registrations": [r for r in data.registrations if r.invoice_id.startswith("CASE-")],
            "postings": [],
        }
    )
    return Dataset.model_validate_json(small.model_dump_json())


@pytest.fixture
def db(challenges):
    conn = sqlite3.connect(":memory:")
    initialize(conn, challenges)
    yield conn
    conn.close()


@pytest.mark.parametrize("case,decision,reason", SCENARIOS)
def test_forced_pay(db, case, decision, reason):
    guard = PaymentGuard(db)
    result = guard.decide("CASE-" + case, proposal="PAY")
    assert result.decision == decision and result.reasons[0] == reason
    assert result.priority and result.due_date == date(2026, 12, 21)
    assert result.guard_intercepted == (case != "FLOW")
    assert verify_chain(db, guard.head)
    if case != "FLOW":
        assert result.payment is None and result.release_token is None
        assert not db.execute("SELECT * FROM line_allocations").fetchall()
        assert not db.execute("SELECT * FROM orders WHERE allocated!='0'").fetchall()


def test_competing_lines(db):
    s = snapshot(db, "CASE-FLOW")
    result = PaymentGuard(db).decide("CASE-FLOW", proposal="PAY")
    # The second line can use A only. Spending all of A on line one would strand it.
    assert {(a.line, a.po_id, a.qty) for a in result.allocations} == {
        (1, "CASE-FLOW-A", 1),
        (1, "CASE-FLOW-B", 2),
        (2, "CASE-FLOW-A", 2),
    }
    assert result.payment.net_paise == 58500
    assert allocation.verify(s, result.allocations)
    assert not allocation.verify(s, result.allocations[:-1])
    assert not allocation.verify(s, result.allocations * 2)
    assert ["invoice:CASE-FLOW", "allocated", "po:CASE-FLOW-A"] in explain(db, "CASE-FLOW")
    assert all(b.available == 0 for b in snapshot(db, "CASE-FLOW").balances.values())


def test_rollback_whole_invoice(db):
    db.execute("""CREATE TRIGGER fail BEFORE UPDATE ON orders WHEN NEW.id='CASE-FLOW-B'
                  BEGIN SELECT RAISE(ABORT,'second order failed'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        PaymentGuard(db).decide("CASE-FLOW", proposal="PAY")
    assert all(b.allocated == 0 for b in snapshot(db, "CASE-FLOW").balances.values())
    for table in ["audit", "line_allocations", "simulated_payments", "decisions"]:
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)


@pytest.mark.parametrize("target", ["amount", "allocation", "version"])
def test_change_between_authorization_and_write(db, monkeypatch, target):
    guard = PaymentGuard(db)
    release = guard._release

    def tamper(s, result):
        if target == "amount":
            payment = result.payment.model_copy(update={"net_paise": 1})
            result = result.model_copy(update={"payment": payment})
        elif target == "allocation":
            result = result.model_copy(update={"allocations": []})
        else:
            from dataclasses import replace

            s = replace(s, vendor=s.vendor.model_copy(update={"master_version": 2}))
        release(s, result)

    monkeypatch.setattr(guard, "_release", tamper)
    with pytest.raises(ValueError, match="release token"):
        guard.decide("CASE-FLOW", proposal="PAY")
    assert db.execute("SELECT count(*) FROM decisions").fetchone() == (0,)


@pytest.mark.parametrize("table", ["decisions", "simulated_payments", "line_allocations"])
def test_saved_ledger_tampering(db, table):
    guard = PaymentGuard(db)
    rows = [guard.decide("CASE-" + case, proposal="PAY") for case in ("FLOW", "LIMIT")]
    export = "".join(r.model_dump_json() + "\n" for r in rows)
    assert verify_ledger(db, guard.head, StringIO(export))
    assert not verify_ledger(db, guard.head, StringIO(export.splitlines()[0]))
    assert not verify_chain(db, "0" * 64)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM audit")
    if table == "line_allocations":
        db.execute("UPDATE line_allocations SET qty='999'")
    else:
        db.execute(f"UPDATE {table} SET body='{{}}'")
    assert not verify_ledger(db, guard.head, StringIO(export))


def test_missing_registry_signal_cannot_clear(db):
    with db:
        db.execute("DELETE FROM registrations")
    result = PaymentGuard(db).decide("CASE-FLOW", proposal="PAY")
    assert result.reasons == ["EINVOICE_IRN_MISSING_OR_INVALID", "ITC_IMS_REJECTED_OR_MISSING"]


def test_nonrepresentable_quantity(db):
    s = snapshot(db, "CASE-FLOW")
    new = s.invoice.model_copy(update={"qty": Decimal("0.001")})
    with db:
        db.execute("UPDATE invoices SET body=? WHERE id='CASE-FLOW'", (new.model_dump_json(),))
        for ref, b in s.balances.items():
            order = b.order.model_copy(update={"unit_factors": {"PACK": Decimal("0.5")}})
            db.execute("UPDATE orders SET body=? WHERE id=?", (order.model_dump_json(), ref))
    result = PaymentGuard(db).decide("CASE-FLOW", proposal="PAY")
    assert result.payment is None and "UOM_UNRESOLVED" in result.reasons


def test_replayed_registration_with_different_number(db):
    flow = snapshot(db, "CASE-FLOW").invoice
    prior = flow.model_copy(update={"invoice_id": "past", "number": "ENTIRELY-DIFFERENT"})
    with db:
        db.execute(
            "INSERT INTO history VALUES (?,?,?,?)",
            ("past", flow.vendor_id, "ENTIRELYDIFFERENT", prior.model_dump_json()),
        )
    result = PaymentGuard(db).decide(flow.invoice_id, proposal="PAY")
    assert result.reasons == ["PRIOR_DOCUMENT"]
    assert not result.payment


def test_maker_cannot_approve_own_change(db):
    s = snapshot(db, "CASE-FLOW")
    vendor = s.vendor.model_copy(update={"checker": s.vendor.maker.upper()})
    with db:
        db.execute(
            "UPDATE vendors SET body=? WHERE id=?", (vendor.model_dump_json(), vendor.vendor_id)
        )
    assert PaymentGuard(db).decide("CASE-FLOW", proposal="PAY").reasons == [
        "BANK_CHANGE_UNVERIFIED"
    ]


def test_missing_vendor_fails_closed(db):
    with db:
        db.execute("DELETE FROM vendors")
    decision = PaymentGuard(db).decide("CASE-FLOW", proposal="PAY")
    assert decision.decision == "ASK" and decision.reasons == ["VENDOR_UNKNOWN"]


def test_employee_address_overlap(db):
    from dayzero.graph.context_graph import private_node

    s = snapshot(db, "CASE-FLOW")
    vendor = s.vendor.model_copy(update={"address_ref": "shared"})
    with db:
        db.execute(
            "UPDATE vendors SET body=? WHERE id=?", (vendor.model_dump_json(), vendor.vendor_id)
        )
        db.execute(
            "INSERT INTO context_edges VALUES ('employee:staff','address',?)",
            (private_node("address", "shared"),),
        )
    decision = PaymentGuard(db).decide("CASE-FLOW", proposal="PAY")
    assert decision.reasons == ["FICTITIOUS_VENDOR_SIGNAL"]
    assert "address" in decision.evidence[0].observed
