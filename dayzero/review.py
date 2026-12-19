"""Read-only local finance report. Omit raw notes, registration and account details."""

import json
from base64 import b64encode
from collections import defaultdict
from pathlib import Path

from dayzero.graph.review_graph import build_review_graph


def write_review(output, data, decisions, close, report):
    steps = defaultdict(list)
    with (output / "trace.jsonl").open() as source:
        for line in source:
            step = json.loads(line)
            if "invoice_id" in step:
                steps[step["invoice_id"]].append(step)
    with (output / "explanations.jsonl").open() as source:
        cards = {card["invoice_id"]: card for card in map(json.loads, source)}
    rows = []
    for inv, result in zip(data.invoices, decisions, strict=True):
        card = cards.get(inv.invoice_id)
        order = card["order"] if card else []
        rows.append(
            {
                "id": inv.invoice_id,
                "number": inv.number,
                "date": inv.invoice_date.isoformat() if inv.invoice_date else None,
                "po": ", ".join(
                    dict.fromkeys(ref for line in inv.lines for ref in line.references)
                ),
                "due": result.due_date.isoformat() if result.due_date else None,
                "priority": result.priority,
                "net": result.payment.net_paise if result.payment else None,
                "allocations": [a.model_dump(mode="json") for a in result.allocations],
                "vendor": inv.vendor_id,
                "buyer": inv.entity_id,
                "gross": inv.gross_paise,
                "action": result.decision,
                "card": card,
                "evidence": [result.evidence[n].model_dump() for n in order],
                "steps": steps[inv.invoice_id],
            }
        )
    rows.sort(
        key=lambda r: (
            r["action"] == "PAY",
            not r["priority"],
            -(r["card"] or {}).get("risk_tier", 0),
            r["action"] != "HOLD",
            -len(r["allocations"]),
            -r["gross"],
        )
    )
    examples = {}
    if report["source"] == "synthetic" and data.documents:
        for name in ("amount.pdf", "scan.png"):
            path = output / "synthetic" / "documents" / name
            if path.is_file() and not path.is_symlink():
                examples[name] = b64encode(path.read_bytes()).decode("ascii")
    payload = json.dumps(
        {
            "rows": rows,
            "companyNames": data.entity_names,
            "companyAliases": data.entity_aliases,
            "invoiceReferences": data.intercompany_references,
            "asOf": data.as_of.isoformat() if data.as_of else None,
            "examples": examples,
            "graph": build_review_graph(rows, data),
            "report": report,
            "pairs": close["matched"],
            "deltas": close["entity_delta_paise"],
            "eliminations": close["eliminations"],
            "ic": close["exceptions"],
            "journals": close["adjustments"],
            "checks": close["checks"],
            "register": close.get("register"),
            "netting": close["netting"],
        },
        separators=(",", ":"),
    ).replace("<", r"\u003c")
    (output / "review.html").write_text(render_review(payload))


def render_review(payload, *, unified=False):
    page = Path(__file__).with_name("review.html").read_text()
    page = page.replace("__UNIFIED__", json.dumps(unified))
    for filename in ("sales.js", "sales-guide.js", "sales-map.js"):
        script = Path(__file__).with_name(filename).read_text() if unified else ""
        page = page.replace("__" + filename + "__", script)
    for filename in (
        "archive.js",
        "workspace.js",
        "sales.css",
        "review.css",
        "review.js",
        "map.js",
        "icons.svg",
        "console.js",
        "console.css",
        "queries.js",
        "guide.js",
        "guide.css",
    ):
        page = page.replace("__" + filename + "__", Path(__file__).with_name(filename).read_text())
    return page.replace("__DATA__", payload)


def current_review(output, *, unified=False):
    """Serve the current UI around a saved batch without rewriting its static report."""
    saved = (output / "review.html").read_text()
    _, marker, rest = saved.partition('<script type="application/json" id="payload">')
    payload, end, _ = rest.partition("</script>")
    if not marker or not end:
        return saved.encode()
    return render_review(payload, unified=unified).encode()
