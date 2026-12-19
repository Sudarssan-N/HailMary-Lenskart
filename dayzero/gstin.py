"""Structural GSTIN check from plan §6.3. Registration evidence comes from the master."""

import re

DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def check_digit(prefix: str) -> str:
    total = sum(sum(divmod(DIGITS.index(c) * (1 + i % 2), 36)) for i, c in enumerate(prefix))
    return DIGITS[-total % 36]


def valid_gstin(value: str) -> bool:
    if not re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", value):
        return False
    return int(value[:2]) in {*range(1, 39), 97, 99} and value[-1] == check_digit(value[:14])
