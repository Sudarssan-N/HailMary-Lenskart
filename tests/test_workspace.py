"""One default launch, one page and two independently bound finance queues."""

import hashlib
import json
import shutil
import sys
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

import pytest

from dayzero import cli
from dayzero.server import review_server


def test_combined_launch_review_and_resume(tmp_path, monkeypatch):
    duckdb = pytest.importorskip("duckdb")
    checkout = Path(cli.__file__).resolve().parents[1]
    shutil.copytree(checkout / "examples/procurement", tmp_path / "examples/procurement")
    monkeypatch.setattr(cli, "__file__", str(tmp_path / "dayzero/cli.py"))
    archive = tmp_path / "lenskart-0-day-close-test.zip"
    archive.write_bytes(b"test digest for an existing snapshot")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    folder = tmp_path / "output" / ("lenskart-" + digest[:12])
    folder.mkdir(parents=True)
    totals = {"orders": 1, "closed": 0, "pending": 0, "exceptions": 1}
    summary = {"archive_sha256": digest, "stores": [{"store": "A"}], "totals": totals}
    (folder / "summary.json").write_text(json.dumps(summary))
    (folder / "daily.json").write_text(json.dumps([totals]))
    with duckdb.connect(str(folder / "close.duckdb")) as db:
        db.execute("""CREATE TABLE orders AS SELECT '5000000210' order_id, 'A' store,
            'I1' invoices, 'EXCEPTION' status, DATE '2026-07-01' business_date,
            'Web' channel, 'BANK' evidence_type, 100 due, 'PG_AMOUNT' errors,
            '' gaps,'P' counterparties,100 matched_batch_net""")
    starts = []
    monkeypatch.setattr("dayzero.server.serve", lambda *args: starts.append(args))
    monkeypatch.setattr(sys, "argv", ["dayzero", "--serve"])
    assert cli.main() == 0
    assert len(starts) == 1
    port, output, invoices, router, orders = starts[0]
    assert port == 8794 and {i.entity_id for i in invoices} == {"SG", "CN"}
    assert orders.path.parent == folder
    with review_server(0, output, invoices, router, orders) as httpd:
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()

        def send(path, body=None, expected=200):
            origin = f"http://127.0.0.1:{httpd.server_port}"
            with closing(HTTPConnection("127.0.0.1", httpd.server_port, timeout=5)) as conn:
                conn.request(
                    "POST" if body else "GET",
                    path,
                    json.dumps(body) if body else None,
                    headers={"Content-Type": "application/json", "Origin": origin},
                )
                with conn.getresponse() as response:
                    assert response.status == expected
                    return response.read() if path == "/" else json.load(response)

        try:
            page = send("/")
            assert page.count(b'id="askForm"') == page.count(b'id="messages"') == 1
            assert b"BILL-401" in page and b"Store matrix" in page and b"iframe" not in page
            assert b"let sales = true" in page
            head = send("/api/finance")["head"]
            assert send("/api/orders/finance")["head"] == digest != head
            body = {"reviewer": "Tester", "action": "confirm", "invoice_id": "5000000210"}
            send("/api/orders/reviews", {**body, "head": head}, 409)
            send("/api/reviews", {**body, "head": digest}, 409)
            send("/api/orders/reviews", {**body, "head": digest})
            assert send("/api/orders?review=confirm")["total"] == 1
            assert send("/api/finance")["reviews"] == []
            send("/api/reviews", {**body, "head": head, "invoice_id": "SG-OVER"})
            assert send("/api/finance")["reviews"][0]["invoice_id"] == "SG-OVER"
            assert send("/api/orders/finance")["reviews"][0]["invoice_id"] == "5000000210"
        finally:
            httpd.shutdown()
            thread.join()
    assert cli.main() == 0
    assert len(starts) == 2 and starts[1][1] == output
    assert (output / "finance.sqlite").is_file()
    assert (folder / "order-reviews.sqlite").is_file()
