"""Bound read-only queries against the optional published order-close snapshot."""

import json
import re
from datetime import date
from urllib.parse import parse_qsl

import duckdb

from evals.order_sample import evaluate

PAGE_SIZE = 20


def rows(db, sql, params):
    cursor = db.execute(sql, params)
    columns = [c[0] for c in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


class Orders:
    def __init__(self, folder):
        self.path = folder / "close.duckdb"
        self.summary = json.loads((folder / "summary.json").read_text())
        self.daily = json.loads((folder / "daily.json").read_text())
        with self.connect() as db:
            self.summary["source_sample"] = evaluate(db, self.summary.get("archive_sha256"))
            counts = db.execute("""SELECT count(*), count(*) FILTER(status='CLOSED'),
                                   count(*) FILTER(status='PENDING'), count(*) FILTER(status='EXCEPTION')
                                   FROM orders""").fetchone()
            for key, n in zip(("orders", "closed", "pending", "exceptions"), counts):
                if n != self.summary["totals"][key] or n != sum(d[key] for d in self.daily):
                    raise ValueError("Inconsistent order-close snapshot")

    def connect(self):
        return duckdb.connect(
            str(self.path), read_only=True, config={"enable_external_access": False}
        )

    def query(self, query, reviews=()):
        pairs = parse_qsl(query, strict_parsing=True, max_num_fields=12)
        args = dict(pairs)
        if len(args) != len(pairs) or any(len(v) > 80 for v in args.values()):
            raise ValueError("Invalid order filters")
        with self.connect() as db:
            if set(args) == {"detail"}:
                oid = args["detail"]
                order = rows(db, "SELECT * FROM orders WHERE order_id=?", [oid])
                if not order:
                    raise KeyError("Unknown order")
                result = {"order": order[0]}
                for table in ("legs", "refunds", "wallet_checks", "lines", "insurance", "pg"):
                    result[table] = rows(db, f"SELECT * FROM {table} WHERE oid=?", [oid])
                # A bank batch can cover many orders and multiple legs in this order.
                result["settlements"] = rows(
                    db,
                    """SELECT * FROM settlements WHERE batch IN
                    (SELECT batch FROM legs WHERE oid=?) ORDER BY batch""",
                    [oid],
                )
                return result
            page = args.pop("page", "0")
            if not re.fullmatch(r"[0-9]{1,6}", page):
                raise ValueError("Invalid page")
            if "business_date" in args:
                date.fromisoformat(args["business_date"])
            enhanced = "stores" in self.summary
            if enhanced and args.get("view") == "settlements":
                del args["view"]
                if args.keys() - {"provider", "result", "batch"}:
                    raise ValueError("Unknown settlement filter")
                where = " AND ".join(f"{k}=?" for k in args) or "TRUE"
                return self._page(
                    db, "settlements", "*", where, list(args.values()), page, "result,settled,batch"
                )
            columns = "order_id,business_date,channel,status,evidence_type,due,errors,gaps"
            clauses, params = [], []
            allowed = {"status", "channel", "business_date", "evidence_type", "order_id"}
            trend = enhanced and args.get("view") == "trend"
            if trend:
                del args["view"]
            if enhanced:
                allowed.add("store")
                if args.get("status") == "OPEN":
                    del args["status"]
                    clauses.append("status IN ('EXCEPTION','PENDING')")
                columns += ",store,invoices,counterparties,matched_batch_net"
                if term := args.pop("search", ""):
                    clauses.append("(order_id=? OR list_contains(string_split(invoices,';'),?))")
                    params.extend([term, term])
                if batch := args.pop("batch", ""):
                    clauses.append("order_id IN (SELECT oid FROM legs WHERE batch=?)")
                    params.append(batch)
                if month := args.pop("month", ""):
                    date.fromisoformat(month + "-01")
                    clauses.append("strftime(business_date, '%Y-%m')=?")
                    params.append(month)
                if reason := args.pop("reason", ""):
                    clauses.append("list_contains(string_split(errors||'|'||gaps,'|'),?)")
                    params.append(reason)
                if disposition := args.pop("review", ""):
                    if disposition not in {"open", "escalate", "confirm"}:
                        raise ValueError("Unknown review state")
                    ids = [x["invoice_id"] for x in reviews if disposition in ("open", x["action"])]
                    clauses.append(
                        "status='EXCEPTION' AND "
                        + ("NOT " if disposition == "open" else "")
                        + "list_contains(?::VARCHAR[], order_id)"
                    )
                    params.append(ids)
            if args.keys() - allowed:
                raise ValueError("Unknown filter")
            clauses.extend(f"{key}=?" for key in args)
            params.extend(args.values())
            if trend:
                where = " AND ".join(clauses) or "TRUE"
                return rows(
                    db,
                    f"""SELECT business_date, count(*) AS orders,
                             count(*) FILTER(status='CLOSED') AS closed,
                             count(*) FILTER(status='PENDING') AS pending,
                             count(*) FILTER(status='EXCEPTION') AS exceptions
                             FROM orders WHERE {where} GROUP BY business_date ORDER BY business_date""",
                    params,
                )
            return self._page(
                db,
                "orders",
                columns,
                " AND ".join(clauses) or "TRUE",
                params,
                page,
                "business_date,order_id",
            )

    @staticmethod
    def _page(db, table, columns, where, params, page, ordering):
        total = db.execute(f"SELECT count(*) FROM {table} WHERE {where}", params).fetchone()[0]
        items = rows(
            db,
            f"SELECT {columns} FROM {table} WHERE {where} ORDER BY {ordering} LIMIT ? OFFSET ?",
            [*params, PAGE_SIZE, int(page) * PAGE_SIZE],
        )
        return {"total": total, "size": PAGE_SIZE, "items": items}
