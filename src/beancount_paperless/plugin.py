"""The Beancount plugin.

    plugin "beancount_paperless" "{'url': 'https://paperless.example.com'}"

With a `url`, each citation gains a link to its document in Paperless:
`paperless: 42` adds `paperless-url: "https://.../documents/42"`, which Fava
shows as a link. Nothing is copied and nothing is fetched while the ledger
loads, and Paperless's own login decides who may open it.

With a `cache` that `beancount-paperless sync` has filled, each citation also
becomes a Document entry Fava serves itself, under the account the document
belongs to, and the citing entry or posting gains `document-paperless:
"42.pdf"`, which Fava shows as a link and resolves by that name. Load Fava's
`link_documents` after this plugin to link the two both ways.

A registered document, `custom "paperless-uncited" 43 Account "why"`, is shown
under its account, tagged #uncited.

A citation that is wrong is an error on its entry, never a crash: one that is
not a bare whole number, a document cited and also registered as uncited, and
-- when the cache has an index -- an ID the cache does not hold, because it is
wrong or because sync has not run since it was cited. A cache with no index
judges nothing, so a ledger checked where Paperless cannot be reached still
loads clean.
"""

from __future__ import annotations

import collections
import datetime as dt
from pathlib import Path

from beancount.core import data

from beancount_paperless import cache as cache_
from beancount_paperless.citations import (
    Citation,
    citations,
    registrations,
    shown,
)
from beancount_paperless.config import ConfigError, base_of, parse

PaperlessError = collections.namedtuple("PaperlessError", "source message entry")

TAG = "paperless"
UNCITED = "uncited"


def account_for(citation: Citation, statement_accounts: set[str]) -> str | None:
    """The account a cited document is shown under.

    A citation on a posting is that posting's. On a balance assertion, or any
    entry with one account, it is that account. On a transaction it is the
    account a balance assertion elsewhere cites the same document for -- it is
    that account's statement -- or else the first income or expense the entry
    records, or else its first posting."""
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
        if account.split(":")[0] in ("Income", "Expenses"):
            return account
    return accounts[0] if accounts else None


def _document(meta_from: dict, date: dt.date, account: str, file: Path,
              tags: frozenset) -> data.Document:
    return data.Document(data.new_metadata(meta_from["filename"], meta_from["lineno"]),
                         date, account, str(file), tags, frozenset())


def _created(document: dict, fallback: dt.date) -> dt.date:
    try:
        return dt.date.fromisoformat(str(document.get("created", ""))[:10])
    except ValueError:
        return fallback


def paperless(entries: list, options_map: dict, config: str | None = None):
    try:
        cfg = parse(config, base_of(options_map))
    except ConfigError as exc:
        meta = data.new_metadata(options_map.get("filename") or "<beancount_paperless>", 0)
        return entries, [PaperlessError(meta, str(exc), None)]

    index = cache_.load(cfg.cache) if cfg.cache else None
    errors = []

    def known(doc: int, meta: dict, entry) -> bool:
        if index is not None and str(doc) not in index:
            errors.append(PaperlessError(
                meta, f"Paperless {doc} is not in the cache: the ID is wrong, or "
                f"beancount-paperless sync has not run since it was cited", entry))
            return False
        return True

    cites = citations(entries)
    regs = registrations(entries)
    good: list[Citation] = []
    for c in cites:
        if c.doc is None:
            errors.append(PaperlessError(
                c.meta, f"{c.key}: {shown(c.value)} is not a Paperless document ID, "
                f"which is a bare whole number", c.entry))
        elif known(c.doc, c.meta, c.entry):
            good.append(c)
    cited = {c.doc for c in good}

    statement_accounts: dict[int, set[str]] = {}
    for c in good:
        if c.posting is None and isinstance(c.entry, data.Balance):
            statement_accounts.setdefault(c.doc, set()).add(c.entry.account)

    def file_of(doc: int) -> Path | None:
        if index is None or str(doc) not in index:
            return None
        file = cache_.path(cfg.cache, index[str(doc)])
        return file if file.exists() else None

    # What each entry and posting gains, keyed by entry index and posting id.
    added: dict[tuple[int, int | None], dict] = collections.defaultdict(dict)
    documents: dict[tuple[int, str], data.Document] = {}
    for c in good:
        where = (c.index, None if c.posting is None else id(c.posting))
        if cfg.url:
            added[where][f"{c.key}-url"] = f"{cfg.url}/documents/{c.doc}"
        file = file_of(c.doc)
        account = account_for(c, statement_accounts.get(c.doc, set()))
        if file is None or account is None:
            continue
        added[where][f"document-{c.key}"] = file.name
        if (c.doc, account) not in documents:
            documents[c.doc, account] = _document(
                c.meta, _created(index[str(c.doc)], c.entry.date), account, file,
                frozenset({TAG}))

    for r in regs:
        meta = r.entry.meta
        if r.doc is None:
            errors.append(PaperlessError(
                meta, f'custom "paperless-uncited" {shown(r.value)} is not a '
                f"Paperless document ID, which is a bare whole number", r.entry))
            continue
        if r.doc in cited:
            errors.append(PaperlessError(
                meta, f"Paperless {r.doc} is registered as uncited, but an entry "
                f"cites it", r.entry))
            continue
        if not known(r.doc, meta, r.entry):
            continue
        if cfg.url:
            added[r.index, None]["paperless-url"] = f"{cfg.url}/documents/{r.doc}"
        file = file_of(r.doc)
        if file is not None and r.account and (r.doc, r.account) not in documents:
            documents[r.doc, r.account] = _document(
                meta, r.entry.date, r.account, file, frozenset({TAG, UNCITED}))

    out = []
    for i, entry in enumerate(entries):
        new = added.get((i, None))
        postings = getattr(entry, "postings", None)
        if postings and any((i, id(p)) in added for p in postings):
            entry = entry._replace(postings=[
                p._replace(meta={**(p.meta or {}), **added[i, id(p)]})
                if (i, id(p)) in added else p
                for p in postings])
        if new:
            entry = entry._replace(meta={**entry.meta, **new})
        out.append(entry)
    return out + list(documents.values()), errors
