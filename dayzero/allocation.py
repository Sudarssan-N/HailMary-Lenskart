"""Exact feasibility for compatible PO lines, using thousandths of an order unit."""

from collections import defaultdict
from decimal import Decimal

import networkx as nx

from dayzero.models import Allocation, Finding


def allocate(s):
    inv = s.invoice
    failures = []
    demands = {}
    accounts = set()

    def flag(reason, ref, actual, expected, step, action="HOLD"):
        failures.append(
            Finding(
                reason=reason,
                reference=ref,
                observed=str(actual),
                expected=str(expected),
                next_step=step,
                disposition=action,
            )
        )

    for n, line in enumerate(inv.lines, 1):
        units = set()
        for ref in line.references:
            if ref not in s.balances:
                flag("PO_UNKNOWN", ref, ref, "known order", "Request the PO reference.", "ASK")
                continue
            po = s.balances[ref].order
            accounts.add(po.gl_account)
            if not po.open:
                flag("PO_CLOSED", ref, "closed", "open", "Confirm purchasing authorization.")
            if po.po_id != ref:
                flag("PO_MISMATCH", ref, po.po_id, ref, "Check order reference.")
            if po.vendor_id != inv.vendor_id:
                flag("VENDOR_MISMATCH", ref, inv.vendor_id, po.vendor_id, "Check the PO supplier.")
            if po.entity_id != inv.entity_id:
                flag(
                    "BUYER_MISMATCH", ref, inv.entity_id, po.entity_id, "Confirm the paying entity."
                )
            if po.item != line.item:
                flag("ITEM_MISMATCH", ref, line.item, po.item, "Verify the item code.")
            if line.gst_bps != po.gst_bps:
                flag("GST_RATE_MISMATCH", ref, line.gst_bps, po.gst_bps, "Check the PO tax rate.")
            factor = Decimal(1) if line.uom == po.uom else po.unit_factors.get(line.uom)
            if factor is None or (line.qty * factor * 1000) % 1:
                flag(
                    "UOM_UNRESOLVED",
                    ref,
                    line.uom,
                    po.uom,
                    "Confirm an exact unit conversion.",
                    "ASK",
                )
                continue
            units.add((po.uom, factor))
            price = po.unit_paise * factor
            if price != line.unit_paise:
                flag(
                    "PRICE_ABOVE_PO" if line.unit_paise > price else "PRICE_BELOW_PO",
                    ref,
                    line.unit_paise,
                    price,
                    "Check the price per invoiced unit.",
                )
        if len(units) > 1:
            flag(
                "UOM_UNRESOLVED",
                line.po_id,
                "conflicting units",
                "one conversion",
                "Reconcile candidate order units.",
                "ASK",
            )
        elif units:
            demands[n] = int(line.qty * units.pop()[1] * 1000)
    if len(accounts) > 1:
        flag(
            "GL_REVIEW",
            inv.invoice_id,
            "multiple accounts",
            "one account",
            "Confirm the accounting split.",
            "ASK",
        )
    if failures:
        return [], failures

    graph = nx.DiGraph()
    for n, line in enumerate(inv.lines, 1):
        graph.add_edge("source", n, capacity=demands[n])
        for ref in line.references:
            graph.add_edge(n, ("po", ref), capacity=demands[n])
    for ref, b in s.balances.items():
        graph.add_edge(("po", ref), "sink", capacity=int(b.available * 1000))
    total, flow = nx.maximum_flow(
        graph, "source", "sink", flow_func=nx.algorithms.flow.edmonds_karp
    )
    if total != sum(demands.values()):
        # Residual cut identifies the competing lines, even when other POs have spare stock.
        _, (left, _) = nx.minimum_cut(graph, "source", "sink")
        lines = [n for n in demands if n in left]
        refs = sorted({ref for n in lines for ref in inv.lines[n - 1].references})
        need = Decimal(sum(demands[n] for n in lines)) / 1000
        ordered = sum(s.balances[r].order.qty - s.balances[r].allocated for r in refs)
        available = sum(s.balances[r].available for r in refs)
        pending = any(s.balances[r].pending for r in refs)
        reason = (
            "PO_BALANCE_EXHAUSTED"
            if need > ordered
            else "GRN_PENDING_TIMING"
            if pending
            else "QTY_EXCEEDS_RECEIPT"
        )
        flag(
            reason,
            refs[0],
            need,
            ordered if need > ordered else available,
            f"Check invoice line(s) {', '.join(map(str, lines))} against accepted receipts for {', '.join(refs)}.",
            "ASK" if reason == "GRN_PENDING_TIMING" else "HOLD",
        )
        return [], failures
    return [
        Allocation(line=n, po_id=node[1], qty=Decimal(amount) / 1000)
        for n in demands
        for node, amount in flow[n].items()
        if amount
    ], []


def verify(s, allocations):
    """Recheck each flow edge and both conservation constraints without the solver."""
    used = defaultdict(Decimal)
    filled = defaultdict(Decimal)
    accounts = set()
    normalized = {}
    quantities = defaultdict(Decimal)
    for a in allocations:
        if not 1 <= a.line <= len(s.invoice.lines) or a.qty <= 0:
            return False
        line = s.invoice.lines[a.line - 1]
        if a.po_id not in line.references or a.po_id not in s.balances:
            return False
        b = s.balances[a.po_id]
        p = b.order
        factor = Decimal(1) if p.uom == line.uom else p.unit_factors.get(line.uom)
        if (
            not factor
            or not p.open
            or p.po_id != a.po_id
            or p.entity_id != s.invoice.entity_id
            or p.vendor_id != s.invoice.vendor_id
            or p.item != line.item
            or p.gst_bps != line.gst_bps
            or line.unit_paise != factor * p.unit_paise
        ):
            return False
        if normalized.setdefault(a.line, (p.uom, factor)) != (p.uom, factor):
            return False
        quantities[a.line] += a.qty
        accounts.add(p.gl_account)
        used[a.po_id] += a.qty
        if b.allocated + used[a.po_id] > min(p.qty, b.received):
            return False
        filled[a.line] += a.qty * p.unit_paise
    return len(accounts) == 1 and all(
        filled[n] == line.qty * line.unit_paise and quantities[n] == line.qty * normalized[n][1]
        for n, line in enumerate(s.invoice.lines, 1)
    )
