"""A public projection of the batch graph for invoice and vendor exploration."""

import networkx as nx


def build_review_graph(rows, data):
    graph = nx.MultiDiGraph()
    for row in rows:
        root = "invoice:" + row["id"]
        graph.add_edge(root, "entity:" + row["buyer"], key="billed_to")
        for step in row["steps"]:
            if step["step"] == "payment_guard":
                for source, relation, target in step["context"]:
                    graph.add_edge(source, target, key=relation)
            elif step["step"] == "document_intake":
                graph.add_edge(root, "file:" + step["source"], key="document")
    # Index only public records. No vendor banking, address or employee nodes.
    for order in data.orders:
        node = "po:" + order.po_id
        if node in graph:
            graph.nodes[node].update(
                item=order.item, qty=str(order.qty), unit=order.uom, price=order.unit_paise
            )
    for receipt in data.receipts:
        node = "receipt:" + receipt.receipt_id
        if node in graph:
            graph.nodes[node].update(
                accepted=str(receipt.accepted),
                pending=receipt.pending,
                date=str(receipt.accepted_on) if receipt.accepted_on else None,
            )
    for node in graph:
        if node.startswith(("vendor:", "po:", "entity:", "file:")):
            graph.nodes[node]["invoices"] = sorted(
                source[8:] for source in graph.predecessors(node) if source.startswith("invoice:")
            )
    return {
        "records": {key: attrs for key, attrs in graph.nodes(data=True) if attrs},
        "links": nx.to_dict_of_lists(graph),
    }
