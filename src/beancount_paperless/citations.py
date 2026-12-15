"""What a ledger cites, read the same way by the plugin and the command line.

A citation is a metadata key `paperless`, or `paperless-2`, `paperless-3` and
so on for more than one, on an entry or on a single posting. Its value is the
document's ID in Paperless, a bare whole number:

    2026-03-07 * "Hardware store" "Cable and connectors"
      paperless: 42
      Expenses:Materials        64.98 USD
      Liabilities:Card

A document no entry can carry -- a statement with no balance assertion, a bill
for nothing -- is registered instead, with why:

    2026-03-13 custom "paperless-uncited" 43 Liabilities:Card "statement"
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from beancount.core import data
from beancount.core.account import TYPE as ACCOUNT_TYPE

# Each matched whole, by fullmatch: `$` also matches before a final newline.
KEY = re.compile(r"paperless(-[1-9][0-9]*)?")
# Keys that look meant as a citation and are not one: `paperless2`,
# `paperless_2`, `paperless-02`. They would otherwise cite nothing, silently.
NEAR_MISS = re.compile(r"paperless[-_]?[0-9]+")
REGISTER = "paperless-uncited"


def paperless_id(value: Any) -> int | None:
    """The document ID a value names, or None if it is not one.

    Only a bare whole number is: a string, even of digits, is not how an ID is
    written, `42.0` is not bare, and True would otherwise read as document 1."""
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal) and (
        not value.is_finite() or value.as_tuple().exponent != 0
    ):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError, ArithmeticError):
        return None
    return n if n == value and n > 0 else None


def shown(value: Any) -> str:
    """A metadata value as it was written, for a message."""
    return f'"{value}"' if isinstance(value, str) else str(value)


@dataclass(frozen=True)
class Citation:
    """One `paperless` key: where it is, and the ID it names (None if none)."""

    index: int
    entry: Any
    posting: data.Posting | None
    key: str
    value: Any
    doc: int | None

    @property
    def meta(self) -> dict:
        return self.posting.meta if self.posting is not None else self.entry.meta


@dataclass(frozen=True)
class Registration:
    """One `custom "paperless-uncited"` entry."""

    index: int
    entry: data.Custom
    value: Any
    doc: int | None
    account: str | None


def citations(entries: list) -> list[Citation]:
    out = []
    for i, entry in enumerate(entries):
        for key, value in (getattr(entry, "meta", None) or {}).items():
            if KEY.fullmatch(key):
                out.append(Citation(i, entry, None, key, value, paperless_id(value)))
        for posting in getattr(entry, "postings", None) or []:
            for key, value in (posting.meta or {}).items():
                if KEY.fullmatch(key):
                    out.append(
                        Citation(i, entry, posting, key, value, paperless_id(value))
                    )
    return out


def registrations(entries: list) -> list[Registration]:
    out = []
    for i, entry in enumerate(entries):
        if not (isinstance(entry, data.Custom) and entry.type == REGISTER):
            continue
        values = entry.values or []
        value = values[0].value if values else None
        account = next((v.value for v in values[1:] if v.dtype == ACCOUNT_TYPE), None)
        out.append(Registration(i, entry, value, paperless_id(value), account))
    return out


def near_misses(entries: list) -> list[tuple[Any, str]]:
    """(entry, key) for every metadata key that looks meant as a citation."""
    out = []
    for entry in entries:
        metas = [getattr(entry, "meta", None) or {}]
        metas += [p.meta or {} for p in getattr(entry, "postings", None) or []]
        out += [
            (entry, key)
            for meta in metas
            for key in meta
            if NEAR_MISS.fullmatch(key) and not KEY.fullmatch(key)
        ]
    return out


def accounted(entries: list) -> tuple[set[int], set[int]]:
    """The documents the ledger cites, and those it registers as uncited, by
    well-formed IDs."""
    return (
        {c.doc for c in citations(entries) if c.doc is not None},
        {r.doc for r in registrations(entries) if r.doc is not None},
    )


def cited_ids(entries: list) -> set[int]:
    """Every document the ledger cites or registers, by a well-formed ID."""
    cited, registered = accounted(entries)
    return cited | registered
