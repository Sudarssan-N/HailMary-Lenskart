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


def test_hosted_roles_and_archive_failure(tmp_path, monkeypatch):
    """A public caller cannot name a reviewer or sign their own dispositions."""
    from time import monotonic, sleep

    from dayzero.finance import Finance
    from dayzero.models import Dataset
    from dayzero.pipeline import run
    from dayzero.providers.router import Router

    pytest.importorskip("duckdb")
    output = tmp_path / "ap"
    output.mkdir()
    data = Dataset.model_validate_json(Path("examples/procurement/dataset.json").read_bytes())
    run(data, output)
    head = Finance(output).head
    origin = "https://demo.example"
    token = "x" * 40
    monkeypatch.setenv("DAYZERO_ORIGIN", origin)
    monkeypatch.setenv("DAYZERO_PROXY_TOKEN", token)
    with review_server(0, output, data.invoices, Router()) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def send(path, status=200, role="reviewer", body=None, **options):
            headers = {
                "Host": "demo.example",
                "Origin": origin,
                "X-Dayzero-Proxy": token,
                "X-Dayzero-User": role,
                "Content-Type": "application/json",
                **options,
            }
            if isinstance(body, dict):
                body = json.dumps({**body, "reviewer": "forged", "head": head})
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=10)) as client:
                client.request("POST" if body else "GET", "/api/" + path, body, headers)
                with client.getresponse() as response:
                    assert response.status == status
                    return json.load(response)

        try:
            send("finance", 403, **{"X-Dayzero-Proxy": "spoofed"})
            send("finance", 403, role="guest")
            send("reviews", 403, body={"action": "sign"})
            send(
                "reviews",
                403,
                role="controller",
                body={"action": "confirm", "invoice_id": "SG-OVER"},
            )
            send(
                "reviews",
                403,
                body={"action": "confirm", "invoice_id": "SG-OVER"},
                Origin="https://unrelated.example",
            )
            for oid in Finance(output).exceptions:
                state = send("reviews", body={"action": "confirm", "invoice_id": oid})
                assert all(r["reviewer"] == "reviewer" for r in state["reviews"])
            signed = send("reviews", role="controller", body={"action": "sign"})
            assert signed["signed"]["reviewer"] == "controller"

            upload = {"Content-Type": "application/zip", "X-Filename": "orders.zip"}
            send("archive", 403, role="controller", body=b"bad", **upload)
            send("archive", 413, body=b"bad", **{**upload, "Content-Length": str(257 * 1024**2)})
            send("archive", 400, body=b"bad", **{**upload, "X-Filename": "../bad.zip"})
            send("archive", 202, body=b"bad", **upload)
            deadline = monotonic() + 10
            while send("archive")["state"] == "processing" and monotonic() < deadline:
                sleep(0.1)
            assert send("archive")["state"] == "failed"
            assert not (tmp_path / "active-orders.json").exists()
            assert send("finance")["signed"] == signed["signed"]
        finally:
            server.shutdown()
            thread.join()


def test_cutoff_views_and_import_restart(tmp_path, monkeypatch):
    import io
    from time import monotonic, sleep

    from dayzero.archive import DAY_ONE, Imports, active_folder
    from dayzero.finance import Review

    duckdb = pytest.importorskip("duckdb")
    from dayzero.orders import Orders

    payload = b"example pack"
    digest = hashlib.sha256(payload).hexdigest()

    def build(archive, folder, progress):
        assert archive.read_bytes() == payload
        for cutoff in ("2027-01-31", DAY_ONE):
            target = folder if cutoff != DAY_ONE else folder / cutoff
            target.mkdir(parents=True)
            totals = {"orders": 1, "closed": 0, "pending": 0, "exceptions": 1}
            summary = {
                "archive_sha256": digest,
                "stores": [{"store": "A"}],
                "totals": totals,
                "snapshot": cutoff,
            }
            (target / "summary.json").write_text(json.dumps(summary))
            (target / "daily.json").write_text(json.dumps([totals]))
            with duckdb.connect(str(target / "close.duckdb")) as db:
                db.execute("""CREATE TABLE orders AS SELECT '1' order_id,'A' store,10 due,
                    DATE '2026-12-01' business_date,
                    'EXCEPTION' status,'PG_AMOUNT' errors,'' gaps""")

    def wait(imports):
        deadline = monotonic() + 10
        while imports.busy.locked() and monotonic() < deadline:
            sleep(0.05)
        assert not imports.busy.locked()

    monkeypatch.setattr("dayzero.archive.build", build)
    imports = Imports(tmp_path, None)
    imports.receive(io.BytesIO(payload), len(payload), "one.zip")
    wait(imports)
    assert imports.status["state"] == "ready"
    final = imports.book.views[""][1]
    first = imports.book.views[DAY_ONE][1]
    final.submit(Review(head=final.head, reviewer="R", action="confirm", invoice_id="1"))
    assert not first.state()["reviews"]
    with pytest.raises(ValueError, match="Batch changed"):
        first.submit(Review(head=final.head, reviewer="R", action="confirm", invoice_id="1"))
    restored = Imports(tmp_path, Orders(active_folder(tmp_path)))
    assert restored.book.views[""][0].summary["archive"] == "one.zip"
    assert restored.book.views[DAY_ONE][0].summary["quarter"]["exceptions"] == 1
    assert restored.book.views[""][1].state()["reviews"] == final.state()["reviews"]
    assert not list(tmp_path.glob(".upload-*"))
    monkeypatch.setattr("dayzero.archive.build", lambda *args: None)
    restored.receive(io.BytesIO(b"invalid"), 7, "bad.zip")
    wait(restored)
    assert restored.status["state"] == "failed"
    assert active_folder(tmp_path).name == "lenskart-" + digest[:12]
    assert restored.book.views[""][1].state()["reviews"] == final.state()["reviews"]


def test_reject_archive_paths_and_bombs():
    import io
    import zipfile

    from order_close.ingest import validated_members

    for name in ("../../bank/file.TXT", "/bank/a", "pg/../../x", "bank/dir\\file"):
        with zipfile.ZipFile(io.BytesIO(), "w") as archive:
            archive.writestr(name, b"x")
            with pytest.raises(ValueError, match="Invalid ZIP entry"):
                list(validated_members(archive))
    with zipfile.ZipFile(io.BytesIO(), "w") as archive:
        archive.writestr("sales_report/a.csv", b"x")
        archive.infolist()[0].file_size = 3 * 1024**3
        with pytest.raises(ValueError, match="expanded size"):
            list(validated_members(archive))


def test_resumable_archive_parts(tmp_path, monkeypatch):
    import io
    from time import monotonic, sleep

    from dayzero.archive import PART_SIZE, Imports

    block = b"x" * PART_SIZE
    payload = block + b"end"
    digest = hashlib.sha256(payload).hexdigest()
    received = []

    def inspect(archive, folder, progress):
        received.append(archive.read_bytes())
        raise ValueError("Synthetic test pack")

    def save(imports, part, payload_part, declared=digest):
        return imports.receive_part(
            io.BytesIO(payload_part), len(payload_part), "test.zip", declared, part, len(payload)
        )

    def finish(imports):
        deadline = monotonic() + 5
        while imports.busy.locked() and monotonic() < deadline:
            sleep(0.05)
        assert imports.status["state"] == "failed"

    monkeypatch.setattr("dayzero.archive.build", inspect)
    uploads = Imports(tmp_path, None)
    with pytest.raises(ValueError, match="Invalid ZIP part"):
        save(uploads, 1, block)
    with pytest.raises(ValueError, match="Invalid ZIP part"):
        save(uploads, 0, block, "../bad")
    with pytest.raises(OSError, match="Incomplete"):
        uploads.receive_part(io.BytesIO(b""), PART_SIZE, "test.zip", digest, 0, len(payload))
    assert save(uploads, 1, b"end")["parts"] == [1]
    assert save(uploads, 1, b"end")["parts"] == [1]
    uploads.expiry.cancel()
    resumed = Imports(tmp_path, None)
    assert resumed.status["parts"] == [1]
    save(resumed, 0, block)
    finish(resumed)
    assert received == [payload]
    assert not resumed.manifest.exists()
    assert not list(tmp_path.glob(".upload-*"))
    assert save(resumed, 0, block)["parts"] == [0]
    save(resumed, 1, b"bad")
    finish(resumed)
    assert received == [payload]
    assert not (tmp_path / "active-orders.json").exists()
    resumed.expiry.cancel()
