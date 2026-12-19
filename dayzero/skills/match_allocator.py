"""Propose a complete allocation. The guard independently verifies conservation."""

from dayzero.allocation import allocate
from dayzero.db.store import Snapshot


def propose(s: Snapshot) -> str:
    _, failures = allocate(s)
    if any(f.disposition == "HOLD" for f in failures):
        return "HOLD"
    return "ASK" if failures else "PAY"
