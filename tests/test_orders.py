"""Small substitute snapshot, so CI does not need the workshop archive."""

import json

import pytest


@pytest.fixture(scope="module")
def orders(tmp_path_factory):
    duckdb = pytest.importorskip("duckdb")
    from dayzero.orders import Orders

    root = tmp_path_factory.mktemp("orders")
    totals = {"closed": 0, "pending": 21, "exceptions": 1, "orders": 22}
    (root / "summary.json").write_text(json.dumps({"totals": totals}))
    (root / "daily.json").write_text(json.dumps([totals]))
    with duckdb.connect(str(root / "close.duckdb")) as db:
        db.execute("""CREATE TABLE orders AS SELECT '00'||i AS order_id, DATE '2026-07-01' business_date,
            'Web' channel, IF(i=1,'EXCEPTION','PENDING') status,'BANK' evidence_type,199900 due,
            IF(i=1,'PG_AMOUNT','') errors,IF(i=1,'','BANK_DIFFERENCE') gaps FROM range(1,23) t(i)""")
        db.execute("""CREATE TABLE legs AS SELECT * FROM (VALUES
            ('001',199900,197400,'a'),('002',7000,7000,'b|jul'),('002',2000,2000,'b|jul'))
            t(oid,expected_amount,observed_amount,batch)""")
        db.execute("""CREATE TABLE settlements AS SELECT * FROM (VALUES
            ('a',0,29),('b|jul',-10000,347)) t(batch,difference,orders)""")
        for table in ("refunds", "wallet_checks", "lines", "insurance", "pg"):
            db.execute(f"CREATE TABLE {table}(oid VARCHAR)")
    return Orders(root)


def test_bounded_filter_and_exact_lookup(orders):
    assert orders.query("status=PENDING&page=1")["total"] == 21
    assert len(orders.query("status=PENDING&page=1")["items"]) == 1
    queue = orders.query("channel=Web&status=EXCEPTION&business_date=2026-07-01")
    assert queue["items"][0]["order_id"] == "001"
    assert not orders.query("order_id=1")["items"]
    assert not orders.query("channel=Other")["items"]
    for query in ("page=-1", "page=1&page=2", "unknown=bad", "business_date=bad"):
        with pytest.raises(ValueError):
            orders.query(query)
    with pytest.raises(KeyError):
        orders.query("detail=unknown")


def test_bank_grain(orders):
    mismatch = orders.query("detail=001")
    leg = mismatch["legs"][0]
    assert leg["expected_amount"] - leg["observed_amount"] == 2500
    assert mismatch["settlements"][0]["difference"] == 0
    shared = orders.query("detail=002")
    assert len(shared["legs"]) == 2
    assert shared["settlements"] == [{"batch": "b|jul", "difference": -10000, "orders": 347}]


def test_zip_workspace_links_and_separate_signoff(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    from dayzero.finance import Finance, Review
    from dayzero.orders import Orders
    from dayzero.review import render_review

    totals = {"closed": 1, "pending": 1, "exceptions": 1, "orders": 3}
    data = {"totals": totals, "stores": [{"store": "A"}], "archive_sha256": "snapshot"}
    (tmp_path / "summary.json").write_text(json.dumps(data))
    (tmp_path / "daily.json").write_text(json.dumps([totals]))
    with duckdb.connect(str(tmp_path / "close.duckdb")) as db:
        db.execute("""CREATE TABLE orders AS SELECT order_id, store, invoices, status,
            DATE '2026-07-01' business_date, 'Web' channel, 'BANK' evidence_type, 100 due,
            IF(status='EXCEPTION','PG_AMOUNT','') errors,'' gaps,'P' counterparties,100 matched_batch_net
            FROM (VALUES ('1','A','I1;R1','EXCEPTION'),('2','A','I2','PENDING'),
                         ('3','B','I3','CLOSED')) t(order_id,store,invoices,status)""")
        db.execute("CREATE TABLE legs AS SELECT '1' oid,'P|July' batch")
        db.execute("""CREATE TABLE settlements AS SELECT 'P|July' batch,'P' provider,
                      'MATCHED' result,DATE '2026-07-02' settled""")

    orders = Orders(tmp_path)
    for term in ("1", "I1", "R1"):
        assert orders.query(f"search={term}")["items"][0]["order_id"] == "1"
    assert orders.query("month=2026-07&store=A&status=OPEN")["total"] == 2
    assert orders.query("reason=PG_AMOUNT")["total"] == 1
    assert orders.query("view=settlements&provider=P")["items"][0]["batch"] == "P|July"
    assert orders.query("batch=P%7CJuly")["total"] == 1
    assert orders.query("store=A&month=2026-08")["total"] == 0
    trend = orders.query("view=trend&store=A")
    assert len(trend) == 1
    assert [trend[0][key] for key in ("orders", "closed", "pending", "exceptions")] == [2, 0, 1, 1]
    assert orders.query("view=trend&batch=P%7CJuly")[0]["exceptions"] == 1
    assert orders.query("view=trend&store=missing") == []
    assert orders.query("search=I")["total"] == 0
    with pytest.raises(ValueError):
        orders.query("view=unknown")
    finance = Finance(tmp_path, orders)
    assert orders.query("review=open")["total"] == 1

    def review(action, oid=None):
        return finance.submit(
            Review(head="snapshot", reviewer="Tester", action=action, invoice_id=oid)
        )

    with pytest.raises(ValueError, match="Only batch exceptions"):
        review("confirm", "2")
    with pytest.raises(ValueError, match="every exception"):
        review("sign")
    reviews = review("escalate", "1")["reviews"]
    assert orders.query("review=open", reviews)["total"] == 0
    assert orders.query("review=escalate", reviews)["total"] == 1
    review("sign")
    with pytest.raises(ValueError, match="already signed"):
        review("confirm", "1")
    assert orders.query("status=EXCEPTION")["total"] == 1
    assert not (tmp_path / "finance.sqlite").exists()
    page = render_review("{}", unified=True).encode()
    assert b"Store matrix" in page and b"__sales." not in page and b"__DATA__" not in page
    for label in (b"Relationship map", b"Ask Day Zero", b"Decision trace", b"Store network"):
        assert label in page
    assert b"__sales-" not in page and b"__guide." not in page


def test_source_sample_checks_reason_status_missing_and_scope():
    from evals.order_sample import ARCHIVE, LABELS, evaluate

    duckdb = pytest.importorskip("duckdb")
    with duckdb.connect() as db:
        assert evaluate(db, "another archive") is None
        db.execute(
            "CREATE TABLE orders(order_id VARCHAR,status VARCHAR,errors VARCHAR,gaps VARCHAR)"
        )
        db.executemany(
            "INSERT INTO orders VALUES (?,?,?,?)",
            [(oid, status, code, "") for oid, status, code, _ in LABELS],
        )
        assert evaluate(db, ARCHIVE)["passed"] == 15
        db.execute("DELETE FROM orders WHERE order_id=?", [LABELS[0][0]])
        db.execute("UPDATE orders SET status='CLOSED' WHERE order_id=?", [LABELS[1][0]])
        db.execute("UPDATE orders SET errors='OTHER' WHERE order_id=?", [LABELS[2][0]])
        score = evaluate(db, ARCHIVE)
        assert score["total"] == 15 and score["passed"] == 12
