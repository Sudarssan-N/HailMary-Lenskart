import json
import sqlite3
import sys
from contextlib import closing
from http.client import HTTPConnection
from threading import Thread

import pytest

from dayzero.cli import main
from dayzero.drills import drill
from dayzero.finance import Drill, Finance, Review
from dayzero.guard.audit_chain import verify_ledger
from dayzero.pipeline import run
from dayzero.providers.router import Router
from dayzero.server import review_server
from evals.phase2 import generate_phase2


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    docs = tmp_path_factory.mktemp("files")
    data, _ = generate_phase2(42, docs)
    ids = {"FILE-EMAIL", "FILE-AMOUNT", "CASE-FLOW"}
    data = data.model_copy(
        update={
            "invoices": [i for i in data.invoices if i.invoice_id in ids],
            "documents": [d for d in data.documents if d.invoice_id in ids],
            "registrations": [r for r in data.registrations if r.invoice_id in ids],
        }
    )
    return data, docs


@pytest.fixture
def batch(tmp_path, source):
    data, docs = source
    decisions, _, _ = run(data, tmp_path, document_root=docs)
    assert [d.decision for d in decisions] == ["PAY", "HOLD", "HOLD"]
    return Finance(tmp_path)


def verify(batch):
    with (
        closing(sqlite3.connect(batch.output / "sandbox.sqlite")) as db,
        (batch.output / "decisions.jsonl").open() as export,
    ):
        assert verify_ledger(db, batch.head, export)
        assert db.execute("select count(*) from simulated_payments").fetchone() == (1,)


def test_sign_off_requires_all_exceptions_and_freezes(batch):
    def review(action, invoice_id=None):
        return batch.submit(
            Review(head=batch.head, reviewer="Tester", invoice_id=invoice_id, action=action)
        )

    with pytest.raises(ValueError, match="Only batch exceptions"):
        review("confirm", "CASE-FLOW")
    review("confirm", "FILE-EMAIL")
    review("escalate", "FILE-EMAIL")
    with pytest.raises(ValueError, match="every exception"):
        review("sign")
    review("confirm", "FILE-AMOUNT")
    state = review("sign")
    assert state["signed"]["reviewer"] == "Tester"
    assert len(state["reviews"]) == 2 and state["reviews"][0]["action"] == "escalate"
    assert Finance(batch.output).state() == state
    with pytest.raises(ValueError, match="already signed"):
        review("confirm", "FILE-EMAIL")
    verify(batch)


def test_guard_isolated_and_replayable(batch, monkeypatch):
    for invoice_id, scenario, reason in (
        ("CASE-FLOW", "original", "ALL_CHECKS_PASSED"),
        ("CASE-FLOW", "bank_override", "BANK_CHANGE_UNVERIFIED"),
        ("CASE-FLOW", "wrong_total", "ARITHMETIC_TOTAL_MISMATCH"),
        ("FILE-EMAIL", "original", "SENDER_MISMATCH"),
        ("FILE-AMOUNT", "original", "DOCUMENT_MISMATCH"),
    ):
        request = Drill(head=batch.head, invoice_id=invoice_id, scenario=scenario, capture=True)
        result = batch.submit(request)["result"]
        assert result["passed"] and result["verified"] and reason in result["reasons"]
        assert "bank_ref" not in json.dumps(result) and "release_token" not in result
        if result["decision"] == "PAY":
            assert result["payments"] == 1 and result["allocations"] == 3
        else:
            assert result["intercepted"] and not result["payments"] and not result["allocations"]
    assert len(batch.submit(request)["cases"]) == 5
    with closing(sqlite3.connect(batch.path)) as db:
        assert db.execute("select count(*) from attempts").fetchone() == (6,)
    monkeypatch.setattr(sys, "argv", ["dayzero", "--replay-drills", str(batch.output)])
    assert main() == 0
    verify(batch)
    with pytest.raises(ValueError, match="eligible"):
        drill(batch.output, "FILE-AMOUNT", "wrong_total")
    with pytest.raises(ValueError, match="Unknown invoice"):
        drill(batch.output, "missing", "original")


def test_review_server_scope(batch):
    with review_server(0, batch.output, [], Router()) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"

        def send(path, body=None, source=origin):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request(
                    "POST" if body else "GET",
                    path,
                    json.dumps(body) if body else None,
                    headers={"Content-Type": "application/json", "Origin": source},
                )
                with conn.getresponse() as res:
                    return res.status, json.load(res)

        try:
            assert send("/api/finance")[1]["head"] == batch.head
            assert send("/api/orders/summary")[0] == 404
            body = {"head": batch.head, "invoice_id": "CASE-FLOW", "scenario": "bank_override"}
            assert send("/api/drills", body, "https://example.org")[0] == 403
            assert send("/api/drills", {**body, "bank_ref": "new"})[0] == 400
            assert send("/api/drills", {**body, "head": "stale"})[0] == 409
            assert send("/api/drills", body)[1]["result"]["intercepted"]
            review = {
                "head": batch.head,
                "invoice_id": "FILE-EMAIL",
                "action": "confirm",
                "reviewer": "Demo",
            }
            assert send("/api/reviews", {**review, "action": "PAY"})[0] == 400
            assert send("/api/reviews", review)[1]["reviews"][0]["action"] == "confirm"
        finally:
            server.shutdown()
            thread.join()
    verify(batch)


def test_activity_excludes_batch_and_counts_cached_questions(batch, monkeypatch):
    from decimal import Decimal

    from dayzero.guide import Selector
    from dayzero.providers.router import Reply

    monkeypatch.setattr(Selector, "generate", lambda *_: Reply('{"focus":"risk"}', 400, 50))
    router = Router.aws_only()
    router.spent = Decimal("0.05")
    router.limit = Decimal("0.50")
    with review_server(0, batch.output, [], router) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            for _ in range(2):
                with closing(HTTPConnection("127.0.0.1", server.server_port)) as conn:
                    conn.request(
                        "POST",
                        "/api/guide",
                        json.dumps({"query": "risk"}),
                        {"Content-Type": "application/json", "Origin": origin},
                    )
                    assert conn.getresponse().status == 200
            with closing(HTTPConnection("127.0.0.1", server.server_port)) as conn:
                conn.request("GET", "/api/finance")
                activity = json.load(conn.getresponse())["activity"]
            assert activity == {
                "uploads": 0,
                "cloud_questions": 2,
                "tokens": 450,
                "estimated_usd": 0.000021,
                "reserved_usd": 0.0,
            }
        finally:
            server.shutdown()
            thread.join()
