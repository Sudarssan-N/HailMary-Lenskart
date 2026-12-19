"""Exercise the tool contract, cost boundaries, and offline query logic without credentials."""

import json
import shutil
import subprocess
from decimal import Decimal
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

import pytest

from dayzero.guide import Guide
from dayzero.providers import aws
from dayzero.providers.router import Router
from dayzero.review import current_review
from dayzero.server import review_server


class BedrockStub:
    def __init__(self):
        self.calls = []
        self.tool = {"name": "inspect_invoice", "input": {"focus": "risk"}}

    def converse(self, **params):
        self.calls.append(params)
        return {
            "stopReason": "tool_use",
            "output": {"message": {"content": [{"toolUse": self.tool}]}},
            "usage": {"inputTokens": 400, "outputTokens": 50},
        }


def test_guide_tool_and_cost():
    client = BedrockStub()
    guide = Guide(client)
    query = "Is this fraud?"
    result, cost = guide.select(query, Decimal(1))
    assert result["plan"] == {"tool": "inspect_invoice", "focus": "risk"}
    assert cost == Decimal("0.000021")
    assert guide.select(query, Decimal(0)) == (result, 0)
    assert guide.select("new", Decimal("0.0009"))[0]["plan"] is None
    guide.router.spent = Decimal("0.0091")
    assert guide.select("another", Decimal(1))[0]["plan"] is None
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["modelId"] == aws.MICRO
    assert call["toolConfig"]["toolChoice"] == {"any": {}}
    assert call["messages"] == [{"role": "user", "content": [{"text": query}]}]
    assert call["inferenceConfig"]["maxTokens"] == 80
    assert {t["toolSpec"]["name"] for t in call["toolConfig"]["tools"]} == {
        "inspect_invoice",
        "find_invoices",
        "open_view",
    }


@pytest.mark.parametrize(
    "tool",
    [
        {"name": "pay", "input": {"focus": "risk"}},
        {"name": "inspect_invoice", "input": {"focus": "decision", "invoice": "X"}},
        {"name": "open_view", "input": {"focus": "https://example.org"}},
    ],
)
def test_guide_rejects_unknown_tools_and_arguments(tool):
    client = BedrockStub()
    client.tool = tool
    result, cost = Guide(client).select("show this invoice", Decimal(1))
    assert result["plan"] is None and cost > 0


def test_failed_request_reserves_and_stops():
    class Broken:
        def converse(self, **kwargs):
            raise RuntimeError("sensitive error")

    guide = Guide(Broken())
    result, cost = guide.select("payment", Decimal(1))
    assert result == {"plan": None, "session_usd": 0, "reserved_usd": 0.001}
    assert cost == Decimal("0.001")
    assert guide.select("risk", Decimal(1))[1] == 0


def test_guide_endpoint(monkeypatch, tmp_path):
    client = BedrockStub()
    monkeypatch.setattr(aws, "client", lambda *args: client)
    router = Router.aws_only()
    router.spent = router.limit - router.reserve
    with review_server(0, tmp_path, [], router) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"

        def post(body, source=origin):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            conn.request(
                "POST",
                "/api/guide",
                json.dumps(body),
                {"Content-Type": "application/json", "Origin": source},
            )
            with conn.getresponse() as res:
                return res.status, json.load(res)

        try:
            assert post({"query": "risk"}, "https://example.org")[0] == 403
            assert post({"query": "   "})[0] == 400
            assert post({"query": "a" * 241})[0] == 400
            assert post({"query": "why", "invoice": "no"})[0] == 400
            assert post({"query": "risk", "workspace": "unknown"})[0] == 400
            assert post({"query": "risk", "workspace": "orders"})[0] == 409
            assert not client.calls
            assert post({"query": "risk"})[1]["plan"]["focus"] == "risk"
            assert post({"query": "other"})[1]["plan"] is None
            assert len(client.calls) == 1
            assert not list(tmp_path.iterdir())
        finally:
            server.shutdown()
            thread.join()


def test_saved_batch_uses_current_template(tmp_path):
    path = tmp_path / "review.html"
    old = '<script type="application/json" id="payload">{"rows":[]}</script>'
    path.write_text(old)
    served = current_review(tmp_path).decode()
    assert old in served and path.read_text() == old
    assert "function showTrace(" in served and "function resolveQuery(" in served
    assert "__guide." not in served and "__queries." not in served


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for browser-free JS tests")
def test_local_queries():
    script = Path(__file__).parents[1] / "dayzero" / "queries.js"
    subprocess.run(
        ["node", "-"],
        input="""
const assert = require('node:assert/strict');
const docs = () => [];
const actions = {HOLD:'On hold', PAY:'Eligible to pay'};
const money = n => String(n/100);
const value = (_, v) => v;
const common = {vendor:'V343', buyer:'E00', number:'INV-1', evidence:[]};
const paid = {...common, id:'DOC00001', po:'PO-1', action:'PAY', net:58500};
const held = {...common, id:'DOC01123', po:'PO-2', action:'HOLD',
  card:{owner:'Treasury'}, evidence:[{reason:'BANK_CHANGE_UNVERIFIED', next_step:'Verify the account.'}]};
const rows = [paid,held];
"""
        + script.read_text()
        + """
const plan = text => localPlan(resolveQuery(text));
assert.deepEqual(resolveQuery('Show V343 bills').matches, rows);
assert.deepEqual(resolveQuery('Explain INV-1').matches, rows);
assert.deepEqual(resolveQuery('Explain INV-1 on PO-2').matches, [held]);
assert.deepEqual(resolveQuery('Why was doc01123 held?').matches, [held]);
assert.equal(resolveQuery('why was DOC011234 paid?').unknown, true);
assert.equal(resolveQuery('show bills for vendor Acme').unknown, true);
assert.equal(resolveQuery('show payments to Acme').unknown, true);
assert.equal(resolveQuery('show bills for this vendor').unknown, false);
assert.equal(plan('show fraud flags').tool, 'find_invoices');
assert.equal(plan('was this bill paid?').tool, 'inspect_invoice');
assert.equal(plan('which of those were paid?').focus, 'PAY');
assert.equal(plan('who is the vendor for this bill?').focus, 'vendor');
assert.equal(plan('vendor network').focus, 'network');
assert.equal(plan('what next?').focus, 'next');
assert.equal(plan('is this fraud?').focus, 'risk');
assert.deepEqual(rows.filter(selectors.risk), [held]);
assert.match(explainRow(held,'risk'), /does not establish fraud/);
assert.match(explainRow(paid,'decision'), /simulated net payment of 585. No money moved/);
assert.match(explainRow(held,'decision'), /No simulated payment/);
""",
        text=True,
        check=True,
    )


def test_guide_recovers_after_mfa_refresh(monkeypatch):
    class Expired(Exception):
        def __init__(self):
            self.response = {"Error": {"Code": "ExpiredTokenException"}}

    class ExpiredClient:
        def converse(self, **kwargs):
            raise Expired

    clients = iter([ExpiredClient(), BedrockStub()])
    monkeypatch.setattr(aws, "client", lambda *args: next(clients))
    guide = Guide()
    failed, _ = guide.select("risk", Decimal(1))
    assert failed["session_expired"] and failed["session_usd"] == 0
    refreshed, cost = guide.select("risk", Decimal(1))
    assert refreshed["plan"]["focus"] == "risk"
    assert refreshed["session_usd"] == float(cost)


def test_sales_guide_is_lazy_and_limited_to_sales_tools(monkeypatch):
    client = BedrockStub()
    started = []

    def factory(service, profile):
        started.append(service)
        return client

    monkeypatch.setattr(aws, "client", factory)
    assert not Router().guide_enabled
    router = Router.aws_only(guide_only=True)
    assert not started and router.guide_enabled and router.textract is None
    guide = Guide()
    client.tool = {"name": "inspect_order", "input": {"focus": "bank"}}
    result, cost = guide.select("What reached the bank?", router.limit, workspace="orders")
    assert started == ["bedrock-runtime"]
    assert result["plan"] == {"tool": "inspect_order", "focus": "bank"}
    assert cost == Decimal("0.000021")
    assert {x["toolSpec"]["name"] for x in client.calls[0]["toolConfig"]["tools"]} == {
        "inspect_order",
        "find_orders",
        "open_view",
    }
    client.tool = {"name": "inspect_invoice", "input": {"focus": "decision"}}
    assert guide.select("AP bill", router.limit, workspace="orders")[0]["plan"] is None
    client.tool = {"name": "open_view", "input": {"focus": "approve"}}
    assert guide.select("approve this order", router.limit, workspace="orders")[0]["plan"] is None


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for browser-free JS tests")
def test_local_sales_guide():
    assets = Path(__file__).parents[1] / "dayzero"
    subprocess.run(
        ["node", "-"],
        input=(assets / "map.js").read_text()
        + (assets / "sales-guide.js").read_text()
        + """
const assert = require('node:assert/strict');
const storeName = code => code;
const resultLabels = {BANK_DIFFERENCE:'Bank difference'};
const title = s => s;
assert.equal(localPlan("how many pending orders for hkc918?").focus, "pending");
assert.equal(localPlan("why this exception?").focus, "decision");
assert.equal(localPlan("what else shares the batch?").focus, "batch");
assert.equal(localPlan("what hit the bank?").focus, "bank");
assert.equal(localPlan("token usage").focus, "usage");
assert.match(legText({provider:'P',leg:'CAPTURE',expected_amount:199900,observed_amount:197400}),/25.00 short/);
assert.match(legText({provider:'P',leg:'CAPTURE',expected_amount:199900,observed_amount:null}),/no observed amount/);
assert.match(batchText({result:'BANK_DIFFERENCE',orders:347,difference:-10000}),/across the entire batch/);
""",
        text=True,
        check=True,
    )


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for browser-free JS tests")
def test_company_context_conversation_and_tool_constraints():
    queries = Path(__file__).parents[1] / "dayzero" / "queries.js"
    subprocess.run(
        ["node", "-"],
        input="""
const assert = require('node:assert/strict');
const docs = () => [];
const companyIds = ['SG', 'CN', 'EMPTY'];
const companyNames = {SG:'Lenskart Singapore', CN:'Lenskart China'};
const companyAliases = {SG:['Singapore','Shared'], CN:['China','Chinese company','Shared']};
const common = {vendor:'V-17', number:'INV-4', action:'HOLD', evidence:[]};
const sg = {...common, id:'SG-OVER', buyer:'SG', po:'PO-201',
  paths:[{pr:'PR-101',receipts:['GRN-301']}],
  evidence:[{reason:'PR_BUDGET_EXCEEDED'}]};
const cn = {...common, id:'CN-BANK', buyer:'CN', po:'PO-204'};
const rows = [sg,cn];
"""
        + queries.read_text()
        + """
const start = resolveQuery('Show bills for company Singapore');
assert.equal(start.scope, 'SG');
assert.equal(start.unknown,false);
assert.deepEqual(resolveQuery('show bills for V-17', start.scope).matches,[sg]);
assert.deepEqual(resolveQuery('explain INV-4', 'SG').matches,[sg]);
assert.deepEqual(resolveQuery('why was CN-BANK held?', 'SG').matches,[]);
assert.deepEqual(resolveQuery('why was CN-BANK held in China?', 'SG').matches,[cn]);
assert.equal(resolveQuery('switch to Atlantis','SG').unknown,true);
assert.equal(resolveQuery('switch to Shared','CN').ambiguous,true);
assert.equal(resolveQuery('Singapore and China','SG').ambiguous,true);
assert.equal(resolveQuery('switch to EMPTY','SG').scope,'EMPTY');
assert.equal(resolveQuery('show bills for Lenskart China','SG').scope,'CN');
assert.equal(resolveQuery('all companies','CN').scope,'');
assert.equal(localPlan(resolveQuery('Company summary','CN')).focus,'summary');
const bad = {tool:'open_view', focus:'orders'};
const held = scopedPlan(resolveQuery('which of those are on hold?', 'SG'), bad, 'all');
assert.equal(held.focus,'HOLD');
const again = resolveQuery('same for the Chinese company','SG');
assert.equal(again.scope,'CN');
assert.deepEqual(scopedPlan(again,bad,held.focus),held);
assert.deepEqual(rows.filter(selectors.budget),[sg]);
for (const ref of ['PR-101','GRN-301']) {
  const query = resolveQuery('Trace ' + ref,'SG');
  assert.deepEqual(query.matches,[sg]);
  assert.equal(scopedPlan(query,bad,'all').focus,'purchase');
}
""",
        text=True,
        check=True,
    )


def test_common_guide_scopes_cache_and_shares_budget():
    client = BedrockStub()
    guide = Guide(client)
    question = "What next?"
    ap, cost = guide.select(question, Decimal(1))
    client.tool = {"name": "inspect_order", "input": {"focus": "next"}}
    orders, more = guide.select(question, Decimal(1), workspace="orders")
    assert ap["plan"]["tool"] == "inspect_invoice"
    assert orders["plan"]["tool"] == "inspect_order"
    assert orders["session_usd"] == float(cost + more)
    assert guide.select(question, Decimal(0))[0]["plan"] == ap["plan"]
    assert len(client.calls) == 2


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for browser-free JS tests")
def test_one_conversation_preserves_buyer_while_orders_use_erp_owner():
    queries = Path(__file__).parents[1] / "dayzero" / "queries.js"
    subprocess.run(
        ["node", "-"],
        input="""
const assert = require('node:assert/strict');
const docs = () => [];
const companyIds = ['SG','CN'];
const companyAliases = {SG:['Singapore'],CN:['China','Chinese company']};
const rows = [
  {id:'SG-OVER',number:'BILL-401',buyer:'SG',vendor:'V-17',po:'PO-201'},
  {id:'CN-BANK',number:'BILL-404',buyer:'CN',vendor:'V-17',po:'PO-204'}
];
"""
        + queries.read_text()
        + """
const buyer = resolveQuery('Show bills for Singapore').scope;
function route(q, view='sales') {
  return questionWorkspace(q, resolveQuery(q,buyer), view, 'LKIN');
}
assert.equal(buyer,'SG');
assert.ok(route('switch to order close','review').change);
assert.ok(route('Why is 5000000210 an exception?','review').orders);
assert.equal(route('What hit the bank?').orders,true);
assert.equal(route('Show pending orders for HKC918').store,'HKC918');
assert.ok(route('Show orders for Singapore').error);
assert.ok(route('Show sales for this company').error);
assert.ok(route('Show sales for Atlantis').error);
assert.ok(route('Compare BILL-401 and 5000000210').error);
assert.ok(route('back to procurement').change);
assert.ok(route('please switch to the procurement flow').change);
assert.ok(route('open the order close workspace','review').orders);
for (const q of ['Show supplier bills','Show purchase orders','Explain PO-201',
  'Same for China','BILL-401','Company summary','Show holds','Back to procurement'])
    assert.equal(route(q).orders,false,q);
assert.equal(resolveQuery('Show supplier bills',buyer).unknown,false);
assert.deepEqual(resolveQuery('BILL-404',buyer).matches,[]);
assert.deepEqual(resolveQuery('V-17',buyer).matches,[rows[0]]);
assert.deepEqual(resolveQuery('V-17 in China',buyer).matches,[rows[1]]);
""",
        text=True,
        check=True,
    )
