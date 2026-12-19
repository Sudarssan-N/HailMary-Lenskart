"""Batch-bound local reviewer records. The original payment ledger stays read-only."""

import json
import sqlite3
from contextlib import closing
from typing import Literal

from pydantic import Field

from dayzero.drills import drill
from dayzero.models import Record, Text


class Review(Record):
    head: Text
    reviewer: str = Field(min_length=1, max_length=60, pattern=r"^\S(?:.*\S)?$")
    action: Literal["confirm", "escalate", "sign"]
    invoice_id: Text | None = None


class Drill(Record):
    head: Text
    invoice_id: Text
    scenario: Literal["original", "bank_override", "wrong_total"]
    capture: bool = False


class Finance:
    def __init__(self, output, orders=None):
        self.output = output
        self.order_review = orders is not None
        if orders:
            # Store only local acknowledgement events. The published close remains read-only.
            self.head = orders.summary["archive_sha256"]
            with orders.connect() as db:
                self.exceptions = dict(
                    db.execute(
                        "SELECT order_id,status FROM orders WHERE status='EXCEPTION'"
                    ).fetchall()
                )
            self.path = output / "order-reviews.sqlite"
        else:
            self.head = json.loads((output / "audit.json").read_text())["head"]
            with (output / "decisions.jsonl").open() as source:
                self.exceptions = {
                    d["invoice_id"]: d["decision"]
                    for d in map(json.loads, source)
                    if d["decision"] != "PAY"
                }
            self.path = output / "finance.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS reviews (
                head TEXT NOT NULL, invoice_id TEXT, action TEXT NOT NULL,
                reviewer TEXT NOT NULL, recorded TEXT DEFAULT CURRENT_TIMESTAMP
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

    def _state(self, db):
        db.row_factory = sqlite3.Row
        reviews = {}
        signed = None
        for event in db.execute("SELECT * FROM reviews WHERE head=? ORDER BY rowid", (self.head,)):
            if event["action"] == "sign":
                signed = dict(event)
            else:
                reviews[event["invoice_id"]] = dict(event)
        cases = [
            dict(c)
            for c in db.execute(
                "SELECT invoice_id,scenario FROM cases WHERE head=? ORDER BY rowid", (self.head,)
            )
        ]
        return {
            "head": self.head,
            "reviews": list(reviews.values()),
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
            if request.action == "sign":
                if (
                    request.invoice_id is not None
                    or not self.exceptions
                    or len(state["reviews"]) != len(self.exceptions)
                ):
                    raise ValueError("Review every exception before signing.")
            elif request.invoice_id not in self.exceptions:
                raise ValueError("Only batch exceptions can be reviewed.")
            db.execute(
                "INSERT INTO reviews(head,invoice_id,action,reviewer) VALUES (?,?,?,?)",
                (self.head, request.invoice_id, request.action, request.reviewer),
            )
            return self._state(db)

    def replay(self):
        cases = self.state()["cases"]
        if not cases:
            raise ValueError("No captured drills in this batch")
        return [drill(self.output, **case) for case in cases]
