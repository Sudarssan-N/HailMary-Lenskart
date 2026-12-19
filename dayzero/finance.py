"""Batch-bound local reviewer records. The original payment ledger stays read-only."""

import json
import sqlite3
from contextlib import closing
from typing import Literal
from uuid import uuid4

from pydantic import Field

from dayzero.drills import drill
from dayzero.models import Record, Text


class Review(Record):
    head: Text
    reviewer: str = Field(min_length=1, max_length=60, pattern=r"^\S(?:.*\S)?$")
    action: Literal["confirm", "escalate", "sign", "confirm_group", "false_positive", "retract"]
    invoice_id: Text | None = None
    reason: Text | None = None
    explanation: str | None = Field(default=None, max_length=500)
    route: Literal["treasury", "correction", "amendment"] | None = None
    invoice_ids: list[Text] | None = Field(default=None, min_length=1, max_length=1000)
    disposition: Literal["ASK", "HOLD", "EXCEPTION"] | None = None


class Drill(Record):
    head: Text
    invoice_id: Text
    scenario: Literal[
        "original",
        "bank_override",
        "wrong_total",
        "future_receipt",
        "future_registration",
        "paid_retry",
    ]
    capture: bool = False


class Finance:
    def __init__(self, output, orders=None):
        self.output = output
        self.order_review = orders is not None
        self.exceptions = {}
        self.reasons = {}
        self.groups = {}
        if orders:
            # Store only local acknowledgement events. The published close remains read-only.
            self.head = orders.summary["archive_sha256"]
            if orders.summary.get("snapshot") == "2027-01-01":
                self.head += "@2027-01-01"
            with orders.connect() as db:
                for oid, errors, gaps, store, due in db.execute(
                    "SELECT order_id,errors,gaps,store,due FROM orders WHERE status='EXCEPTION'"
                ).fetchall():
                    self._index(oid, "EXCEPTION", errors.split("|"), store, due, bool(gaps))
            self.path = output / "order-reviews.sqlite"
        else:
            self.head = json.loads((output / "audit.json").read_text())["head"]
            uri = (output / "sandbox.sqlite").resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as db:
                for oid, body, buyer, amount in db.execute(
                    """SELECT invoice_id,d.body,json_extract(i.body,'$.entity_id'),
                       json_extract(i.body,'$.gross_paise') FROM decisions d
                       JOIN invoices i ON i.id=d.invoice_id
                       WHERE json_extract(d.body,'$.decision')!='PAY'"""
                ):
                    d = json.loads(body)
                    self._index(oid, d["decision"], d["reasons"], buyer, amount)
            self.path = output / "finance.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS reviews (
                head TEXT NOT NULL, invoice_id TEXT, action TEXT NOT NULL,
                reviewer TEXT NOT NULL, recorded TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS feedback (
                head TEXT NOT NULL, invoice_id TEXT NOT NULL, reason TEXT NOT NULL,
                action TEXT NOT NULL, reviewer TEXT NOT NULL, explanation TEXT NOT NULL,
                recorded TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS attempts (
                head TEXT NOT NULL, invoice_id TEXT NOT NULL, scenario TEXT NOT NULL,
                decision TEXT NOT NULL, reasons TEXT NOT NULL, passed INTEGER NOT NULL,
                drill_head TEXT NOT NULL, recorded TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS cases (
                head TEXT NOT NULL, invoice_id TEXT NOT NULL, scenario TEXT NOT NULL,
                recorded TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(head,invoice_id,scenario)
            );
            """)

            # Upgrade saved reviewer files without touching the payment sandbox.
            fields = {r[1] for r in db.execute("PRAGMA table_info(reviews)")}
            for name in ("reason", "group_id", "route"):
                if name not in fields:
                    db.execute(f"ALTER TABLE reviews ADD COLUMN {name} TEXT")

    def _index(self, oid, decision, reasons, scope, amount, gaps=False):
        self.exceptions[oid] = decision
        codes = self.reasons[oid] = set(filter(None, reasons))
        # Mixed findings and outstanding evidence need individual attention.
        if len(codes) == 1 and not gaps:
            key = (decision, next(iter(codes)))
            self.groups.setdefault(key, {})[oid] = {"id": oid, "scope": scope, "amount": amount}

    def _state(self, db):
        db.row_factory = sqlite3.Row
        reviews = {}
        signed = None
        for event in db.execute("SELECT * FROM reviews WHERE head=? ORDER BY rowid", (self.head,)):
            if event["action"] == "sign":
                signed = dict(event)
            else:
                reviews[event["invoice_id"]] = dict(event)
        feedback = [
            dict(row)
            for row in db.execute(
                "SELECT * FROM feedback WHERE head=? ORDER BY rowid", (self.head,)
            )
        ]
        flagged = set()
        for event in feedback:
            key = (event["invoice_id"], event["reason"])
            if event["action"] == "false_positive":
                flagged.add(key)
            else:
                flagged.discard(key)
        disputed = {oid for oid, reason in flagged}
        groups = [
            {
                "disposition": decision,
                "reason": reason,
                "members": [
                    item
                    for oid, item in members.items()
                    if oid not in reviews and oid not in disputed
                ],
            }
            for (decision, reason), members in self.groups.items()
        ]
        cases = [
            dict(c)
            for c in db.execute(
                "SELECT invoice_id,scenario FROM cases WHERE head=? ORDER BY rowid", (self.head,)
            )
        ]
        return {
            "head": self.head,
            "reviews": list(reviews.values()),
            "feedback": feedback,
            "groups": [g for g in groups if g["members"]],
            "signed": signed,
            "cases": cases,
        }

    def state(self):
        with closing(sqlite3.connect(self.path)) as db:
            return self._state(db)

    def submit(self, request):
        if request.head != self.head:
            raise ValueError("Batch changed. Reload the console.")
        if isinstance(request, Drill):
            if self.order_review:
                raise ValueError("Payment drills are unavailable for sales orders.")
            result = drill(self.output, request.invoice_id, request.scenario)
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(
                    "INSERT INTO attempts(head,invoice_id,scenario,decision,reasons,passed,drill_head) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (
                        self.head,
                        request.invoice_id,
                        request.scenario,
                        result["decision"],
                        json.dumps(result["reasons"]),
                        result["passed"],
                        result["audit_head"],
                    ),
                )
                if request.capture:
                    db.execute(
                        "INSERT OR IGNORE INTO cases(head,invoice_id,scenario) VALUES (?,?,?)",
                        (self.head, request.invoice_id, request.scenario),
                    )
            return {"result": result, "cases": self.state()["cases"]}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            state = self._state(db)
            if state["signed"]:
                raise ValueError("This list is already signed.")
            self._record(db, request, state)
            return self._state(db)

    def _record(self, db, request, state):
        action, oid = request.action, request.invoice_id
        if action == "confirm_group":
            ids = request.invoice_ids or []
            group = next(
                (
                    g
                    for g in state["groups"]
                    if g["reason"] == request.reason and g["disposition"] == request.disposition
                ),
                None,
            )
            if (
                oid is not None
                or not group
                or not ids
                or len(ids) != len(set(ids))
                or not set(ids) <= {item["id"] for item in group["members"]}
                or request.route
                or request.explanation is not None
            ):
                raise ValueError("Group changed or contains ineligible records. Reload and review.")
            group_id = uuid4().hex
            db.executemany(
                """INSERT INTO reviews(head,invoice_id,action,reviewer,reason,group_id)
                   VALUES (?,?,'confirm',?,?,?)""",
                [(self.head, key, request.reviewer, request.reason, group_id) for key in ids],
            )
            return
        if request.invoice_ids or request.disposition:
            raise ValueError("Unexpected group fields.")
        if action == "sign":
            if (
                oid is not None
                or not self.exceptions
                or {r["invoice_id"] for r in state["reviews"]} != self.exceptions.keys()
            ):
                raise ValueError("Review every exception before signing.")
        elif oid not in self.exceptions:
            raise ValueError("Only batch exceptions can be reviewed.")
        if action in {"false_positive", "retract"}:
            note = (request.explanation or "").strip()
            if not note or request.reason not in self.reasons[oid] or request.route:
                raise ValueError("Select a recorded finding and explain why.")
            last = next(
                (
                    f
                    for f in reversed(state["feedback"])
                    if f["invoice_id"] == oid and f["reason"] == request.reason
                ),
                None,
            )
            if (action == "retract") != bool(last and last["action"] == "false_positive"):
                raise ValueError("Feedback changed. Reload the list.")
            db.execute(
                """INSERT INTO feedback(head,invoice_id,reason,action,reviewer,explanation)
                   VALUES (?,?,?,?,?,?)""",
                (self.head, oid, request.reason, action, request.reviewer, note),
            )
            return
        if request.explanation is not None or request.reason:
            raise ValueError("Unexpected feedback fields.")
        if request.route and (
            action != "escalate"
            or self.order_review
            or (request.route == "amendment" and "PR_BUDGET_EXCEEDED" not in self.reasons[oid])
        ):
            raise ValueError("Invalid follow-up for this exception.")
        db.execute(
            "INSERT INTO reviews(head,invoice_id,action,reviewer,route) VALUES (?,?,?,?,?)",
            (self.head, oid, action, request.reviewer, request.route),
        )

    def replay(self):
        cases = self.state()["cases"]
        if not cases:
            raise ValueError("No captured drills in this batch")
        return [drill(self.output, **case) for case in cases]
