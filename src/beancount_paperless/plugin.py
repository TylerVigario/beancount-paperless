"""The Beancount plugin.

    plugin "beancount_paperless" "{'url': 'https://paperless.example.com'}"

With a `url`, each citation gains a link to its document in Paperless:
`paperless: 42` adds `paperless-url: "https://.../documents/42"`, which Fava
shows as a link. Nothing is copied and nothing is fetched while the ledger
loads, and Paperless's own login decides who may open it.

With a `cache` that `beancount-paperless sync` has filled, each citation also
becomes a Document entry Fava serves itself, under the account the document
belongs to, and the citing entry or posting gains `document-paperless-42:
"42.pdf"`, which Fava shows as a link and resolves by that name. A Document must
have an account, so a citation on an event, which has none, gains its link
alone. The key carries the ID because Fava looks a key up on the entry before
its postings, so two citations sharing one key would open the same file. Load
Fava's `link_documents` after this plugin to link the two both ways.

A registered document, `custom "paperless-uncited" 43 Account "why"`, is shown
under its account, tagged #uncited. Its entry gains no `document-*` key, so
`link_documents` leaves it unlinked, and Fava's journal shows it there rather
than hiding it as #linked.

A citation that is wrong is an error on its entry, never a crash: one that is
not a bare whole number, a key that looks meant as one and is not, a document
cited and also registered as uncited, and a registration under an account the
ledger neither opens nor uses. So is a cache gone stale -- an ID it does not
hold, or a file it names that is gone -- which `sync` mends. A cache with no
index judges nothing, so a ledger checked where Paperless cannot be reached
still loads clean.
"""

from __future__ import annotations

import collections
import datetime as dt
import os
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

from beancount.core import data, getters

from beancount_paperless import cache as cache_
from beancount_paperless.citations import (
    REGISTER,
    Citation,
    citations,
    near_misses,
    registrations,
    shown,
)
from beancount_paperless.config import ConfigError, base_of, parse

TAG = "paperless"
UNCITED = "uncited"


class PaperlessError(NamedTuple):
    """A citation the ledger's own text gets wrong."""

    source: dict
    message: str
    entry: Any


class CacheError(NamedTuple):
    """A cache that has fallen behind the ledger or Paperless; sync mends it."""

    source: dict
    message: str
    entry: Any


def _source(meta: dict | None, fallback: str = "<beancount_paperless>") -> dict:
    meta = meta or {}
    return data.new_metadata(meta.get("filename", fallback), meta.get("lineno", 0))


def account_for(
    citation: Citation,
    statement_accounts: set[str],
    roots: tuple[str, ...] = ("Income", "Expenses"),
) -> str | None:
    """The account a cited document is shown under.

    A citation on a posting is that posting's. On a balance assertion, or any
    entry with one account, it is that account. On a transaction it is the
    account a balance assertion elsewhere cites the same document for -- it is
    that account's statement -- or else the first income or expense the entry
    records, under whatever names the ledger gives those roots, or else its
    first posting."""
    if citation.posting is not None:
        return citation.posting.account
    entry = citation.entry
    if getattr(entry, "account", None):
        return entry.account
    accounts = [p.account for p in getattr(entry, "postings", None) or []]
    for account in accounts:
        if account in statement_accounts:
            return account
    for account in accounts:
        if account.split(":")[0] in roots:
            return account
    return accounts[0] if accounts else None


def paperless(entries: list, options_map: dict, config: str | None = None):
    try:
        return _paperless(entries, options_map, config)
    except Exception as exc:  # noqa: BLE001 -- the promise is errors, never a crash
        return entries, [
            PaperlessError(
                _source({"filename": options_map.get("filename")}),
                f"beancount_paperless failed ({type(exc).__name__}: {exc}); the "
                f"ledger is loaded without it",
                None,
            )
        ]


def _paperless(entries: list, options_map: dict, config: str | None):
    try:
        cfg = parse(config, base_of(options_map))
    except ConfigError as exc:
        return entries, [
            PaperlessError(
                _source({"filename": options_map.get("filename")}), str(exc), None
            )
        ]

    index = cache_.load(cfg.cache) if cfg.cache else None
    errors: list = []
    opens = {e.account: e.date for e in entries if isinstance(e, data.Open)}
    # An account used and not opened is Beancount's to report, once every plugin
    # has run: `auto_accounts`, loaded after this one, opens it. A registration
    # is no use of one, so an account only that names is most likely mistyped.
    accounts = getters.get_accounts(entries)
    roots = (
        options_map.get("name_income", "Income"),
        options_map.get("name_expenses", "Expenses"),
    )

    def known(doc: int, meta: dict, entry) -> bool:
        if index is not None and str(doc) not in index:
            errors.append(
                CacheError(
                    _source(meta),
                    f"Paperless {doc} is not in the cache: the ID is "
                    f"wrong, or beancount-paperless sync has not run since it was "
                    f"cited",
                    entry,
                )
            )
            return False
        return True

    def file_of(doc: int, meta: dict, entry) -> Path | None:
        if index is None:
            return None
        file = cache_.path(cfg.cache, index[str(doc)])
        if not os.path.exists(file):  # never raises, where Path.exists can
            errors.append(
                CacheError(
                    _source(meta),
                    f"Paperless {doc}'s file is gone from the cache, "
                    f"cannot be read, or was renamed by Paperless; run "
                    f"beancount-paperless sync",
                    entry,
                )
            )
            return None
        return file

    def dated(doc: int, fallback: dt.date, account: str) -> dt.date:
        """The document's own date, but never before its account opens."""
        try:
            date = dt.date.fromisoformat(str(index[str(doc)].get("created", ""))[:10])
        except ValueError:
            date = fallback
        return max(date, opens.get(account, date))

    def document(
        doc: int, meta: dict, date: dt.date, account: str, file: Path, tags: frozenset
    ) -> data.Document:
        info = index[str(doc)]
        # Not `paperless`: that key is a citation, and this entry cites nothing.
        extra = {"paperless-id": Decimal(doc)}
        if isinstance(info.get("title"), str):
            extra["paperless-title"] = info["title"]
        if cfg.url:
            extra["paperless-url"] = f"{cfg.url}/documents/{doc}"
        return data.Document(
            {**_source(meta), **extra},
            dated(doc, date, account),
            account,
            str(file),
            tags,
            frozenset(),
        )

    for entry, key in near_misses(entries):
        errors.append(
            PaperlessError(
                _source(entry.meta),
                f"{key}: is not a citation key; cite as "
                f"paperless:, then paperless-2:, paperless-3: and on",
                entry,
            )
        )

    # What each entry and posting gains, keyed by entry index and posting id.
    added: dict[tuple[int, int | None], dict] = collections.defaultdict(dict)

    def place(c: Citation) -> tuple[int, int | None]:
        return c.index, None if c.posting is None else id(c.posting)

    good: list[Citation] = []
    cited: set[int] = set()
    for c in citations(entries):
        if c.doc is None:
            errors.append(
                PaperlessError(
                    _source(c.meta),
                    f"{c.key}: {shown(c.value)} is not a Paperless "
                    f"document ID, which is a bare whole number",
                    c.entry,
                )
            )
            continue
        cited.add(c.doc)
        if cfg.url:  # in the cache or not, since the link needs nothing from it
            added[place(c)][f"{c.key}-url"] = f"{cfg.url}/documents/{c.doc}"
        if known(c.doc, c.meta, c.entry):
            good.append(c)

    statement_accounts: dict[int, set[str]] = {}
    for c in good:
        if c.posting is None and isinstance(c.entry, data.Balance):
            statement_accounts.setdefault(c.doc, set()).add(c.entry.account)

    documents: dict[tuple[int, str], data.Document] = {}
    for c in good:
        account = account_for(c, statement_accounts.get(c.doc, set()), roots)
        file = file_of(c.doc, c.meta, c.entry) if account else None
        if file is None:
            continue
        added[place(c)][f"document-paperless-{c.doc}"] = file.name
        if (c.doc, account) not in documents:
            # The entry's own line, so Fava's edit-in-context shows all of it.
            documents[c.doc, account] = document(
                c.doc, c.entry.meta, c.entry.date, account, file, frozenset({TAG})
            )

    for r in registrations(entries):
        meta = r.entry.meta
        if r.doc is None:
            errors.append(
                PaperlessError(
                    _source(meta),
                    f'custom "{REGISTER}" {shown(r.value)} is not a '
                    f"Paperless document ID, which is a bare whole number",
                    r.entry,
                )
            )
            continue
        if r.doc in cited:
            errors.append(
                PaperlessError(
                    _source(meta),
                    f"Paperless {r.doc} is registered as uncited, but "
                    f"an entry cites it",
                    r.entry,
                )
            )
            continue
        if r.account and r.account not in accounts:
            errors.append(
                PaperlessError(
                    _source(meta),
                    f"Paperless {r.doc} is registered under "
                    f"{r.account}, which the ledger neither opens nor uses",
                    r.entry,
                )
            )
            continue
        if cfg.url:
            added[r.index, None]["paperless-url"] = f"{cfg.url}/documents/{r.doc}"
        if not known(r.doc, meta, r.entry):
            continue
        file = file_of(r.doc, meta, r.entry)
        if file is None or not r.account:
            continue
        if (r.doc, r.account) not in documents:
            documents[r.doc, r.account] = document(
                r.doc, meta, r.entry.date, r.account, file, frozenset({TAG, UNCITED})
            )

    out = []
    for i, entry in enumerate(entries):
        new = added.get((i, None))
        postings = getattr(entry, "postings", None)
        if postings and any((i, id(p)) in added for p in postings):
            entry = entry._replace(
                postings=[
                    p._replace(meta={**(p.meta or {}), **added[i, id(p)]})
                    if (i, id(p)) in added
                    else p
                    for p in postings
                ]
            )
        if new:
            entry = entry._replace(meta={**(entry.meta or {}), **new})
        out.append(entry)
    return out + list(documents.values()), errors
