"""The plugin, against invented ledgers and a hand-made cache."""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from beancount import loader
from beancount.core import compare, data

from beancount_paperless import cache as cache_
from beancount_paperless.citations import citations, near_misses
from beancount_paperless.config import ConfigError, parse

URL = "https://paperless.example.com"

RECEIPT = """
2026-03-07 * "Hardware store" "Cable and connectors"
  paperless: 42
  Expenses:Materials        64.98 USD
  Liabilities:Card
"""


def load(path):
    return loader.load_file(str(path))


def messages(errors):
    return [e.message for e in errors]


def crashed(errors):
    """Whether the plugin failed outright, whether or not it caught it."""
    return [
        m
        for m in messages(errors)
        if 'Error applying plugin "beancount_paperless"' in m
        or "beancount_paperless failed" in m
    ]


def line_of(path: Path, text: str) -> int:
    return next(
        n for n, line in enumerate(path.read_text().splitlines(), 1) if text in line
    )


def make_cache(directory, documents):
    """A cache as sync would leave it: {id: (file name, bytes, created)}."""
    directory.mkdir(parents=True, exist_ok=True)
    index = {}
    for doc, (name, body, created) in documents.items():
        (directory / name).write_bytes(body)
        index[str(doc)] = {
            "title": f"Receipt {doc}",
            "created": created,
            "file": name,
            "checksum": "0" * 64,
        }
    (directory / "index.json").write_text(json.dumps({"documents": index}))


def by_narration(entries, narration):
    return next(
        e
        for e in entries
        if isinstance(e, data.Transaction) and e.narration == narration
    )


def documents(entries):
    return {Path(d.filename).name: d for d in entries if isinstance(d, data.Document)}


# Configuration


def test_no_configuration_is_an_error(write_ledger):
    path = write_ledger(RECEIPT, None)
    path.write_text('plugin "beancount_paperless"\n' + path.read_text())
    _, errors, _ = load(path)
    assert any("needs a configuration" in m for m in messages(errors))


@pytest.mark.parametrize(
    "config, expected",
    [
        ({"url": URL, "cahce": "x"}, "unknown configuration keys: cahce"),
        ({"url": "paperless.local"}, "'url' must be"),
        ({"url": "http://"}, "'url' must be"),
        ({"url": "http://host:notaport"}, "'url' must be"),
        ({"url": URL + "/?x=1"}, "'url' must be"),
        ({"url": URL, "version": "newest"}, "'version' must be"),
    ],
)
def test_bad_configuration_is_an_error(write_ledger, config, expected):
    _, errors, _ = load(write_ledger(RECEIPT, config))
    assert any(expected in m for m in messages(errors)), messages(errors)


@pytest.mark.parametrize(
    "url",
    [f"{URL}#", f"{URL}?", f"{URL}/p?#", f" {URL}", f"{URL} ", f"{URL}/a b"]
    + [f"{URL}\n/p", f"{URL}\t"],
)
def test_an_address_no_link_can_follow_is_refused(tmp_path, url):
    with pytest.raises(ConfigError, match="'url' must be .* with no space"):
        parse(repr({"url": url}), tmp_path)


@pytest.mark.parametrize("login", ["me:hunter2@", "me@", "@"])
def test_a_login_in_the_address_is_refused_and_not_repeated(tmp_path, login):
    with pytest.raises(ConfigError, match="user name or password") as refused:
        parse(repr({"url": URL.replace("://", "://" + login)}), tmp_path)
    assert "hunter2" not in str(refused.value)


@pytest.mark.parametrize(
    "url",
    [URL, f"{URL}/@me", "http://[::1]:8000/paperless", "https://b\u00fccher.example"],
)
def test_an_address_links_can_follow_is_kept(tmp_path, url):
    assert parse(repr({"url": url + "/"}), tmp_path).url == url


@pytest.mark.parametrize("path", [r"C:\\Users\\me\\cache", r"C:\\new\\cache"])
def test_a_windows_path_with_backslashes_says_to_use_forward_slashes(
    write_ledger, path
):
    ledger = write_ledger(RECEIPT, None)
    ledger.write_text(
        f"plugin \"beancount_paperless\" \"{{'cache': '{path}'}}\"\n"
        + ledger.read_text()
    )
    _, errors, _ = load(ledger)
    assert any("write paths with forward slashes" in m for m in messages(errors)), (
        messages(errors)
    )


@pytest.mark.parametrize("key", ["cache", "originals", "lock", "token_file"])
def test_a_relative_path_is_refused_where_the_ledgers_folder_is_unknown(
    write_ledger, tmp_path, monkeypatch, key
):
    """Loaded as text, as Beancount loads an encrypted ledger."""
    monkeypatch.chdir(tmp_path)
    text = write_ledger(RECEIPT, {"url": URL, key: "paperless"}).read_text()
    _, errors, _ = loader.load_string(text)
    assert [m for m in messages(errors) if f"'{key}' must be a full path" in m]

    full = (tmp_path / "paperless").as_posix()
    text = write_ledger(RECEIPT, {"url": URL, key: full}).read_text()
    _, errors, _ = loader.load_string(text)
    assert not messages(errors)


# Link mode


def test_link_mode_adds_links_and_nothing_else(write_ledger):
    entries, errors, _ = load(write_ledger(RECEIPT, {"url": URL + "/paperless/"}))
    plain, _, _ = load(write_ledger(RECEIPT, None))
    assert errors == []
    same, missing, extra = compare.compare_entries(plain, entries)  # ignores metadata
    assert same and not missing and not extra
    txn = by_narration(entries, "Cable and connectors")
    assert txn.meta["paperless-url"] == f"{URL}/paperless/documents/42"
    assert not [k for k in txn.meta if k.startswith("document")]


def test_postings_and_numbered_keys(write_ledger):
    body = """
2026-03-08 * "Store" "Two receipts"
  paperless: 7
  paperless-2: 8
  Expenses:Materials        10.00 USD
    paperless: 9
  Liabilities:Card
"""
    entries, errors, _ = load(write_ledger(body, {"url": URL}))
    assert errors == []
    txn = by_narration(entries, "Two receipts")
    assert txn.meta["paperless-url"] == f"{URL}/documents/7"
    assert txn.meta["paperless-2-url"] == f"{URL}/documents/8"
    assert txn.postings[0].meta["paperless-url"] == f"{URL}/documents/9"
    assert "paperless-url" not in (txn.postings[1].meta or {})


def test_wrong_citations_are_errors_on_their_own_lines(write_ledger):
    body = """
2026-03-08 * "Store" "Bad"
  paperless: "42"
  paperless-2: TRUE
  paperless-3: 4.5
  paperless-4: 42.0
  paperless2: 43
  Expenses:Materials        10.00 USD
  Liabilities:Card
"""
    path = write_ledger(body, {"url": URL})
    _, errors, _ = load(path)
    found = {e.message: e.source["lineno"] for e in errors}
    header = line_of(path, '"Store" "Bad"')
    assert found == {
        'paperless: "42" is not a Paperless document ID, which is a bare whole number': header,
        "paperless-2: True is not a Paperless document ID, which is a bare whole number": header,
        "paperless-3: 4.5 is not a Paperless document ID, which is a bare whole number": header,
        "paperless-4: 42.0 is not a Paperless document ID, which is a bare whole number": header,
        "paperless2: is not a citation key; cite as paperless:, then paperless-2:, "
        "paperless-3: and on": header,
    }


# Copy mode


def test_an_existing_document_key_is_kept(write_ledger, tmp_path):
    make_cache(tmp_path / "cache", {42: ("42.pdf", b"%PDF-", "2026-03-07")})
    body = RECEIPT.replace(
        "  paperless: 42\n", '  document: "scan.pdf"\n  paperless: 42\n'
    )
    entries, _, _ = load(write_ledger(body, {"cache": "cache"}))
    txn = by_narration(entries, "Cable and connectors")
    assert txn.meta["document"] == "scan.pdf"
    assert txn.meta["document-paperless-42"] == "42.pdf"


def test_cache_mode_makes_documents_under_the_right_accounts(write_ledger, tmp_path):
    make_cache(
        tmp_path / "cache",
        {
            42: ("42.pdf", b"%PDF-", "2026-03-06"),
            43: ("43.pdf", b"%PDF-", "2026-03-13"),
            44: ("44.jpg", b"\xff\xd8", "2026-03-08"),
        },
    )
    body = (
        RECEIPT
        + """
2026-03-14 balance Liabilities:Card   -89.98 USD
  paperless: 43

2026-03-08 * "Phone company" "Bill paid with materials"
  Expenses:Phone            20.00 USD
  Expenses:Materials         5.00 USD
    paperless: 44
  Liabilities:Card
"""
    )
    path = write_ledger(body, {"cache": "cache", "url": URL})
    entries, errors, _ = load(path)
    assert errors == []
    docs = documents(entries)
    assert docs["42.pdf"].account == "Expenses:Materials"
    assert docs["42.pdf"].date == dt.date(2026, 3, 6)
    assert docs["43.pdf"].account == "Liabilities:Card"
    assert docs["44.jpg"].account == "Expenses:Materials"
    assert all(d.tags == {"paperless"} for d in docs.values())
    assert docs["44.jpg"].meta["lineno"] == line_of(path, "Bill paid with materials")
    assert docs["42.pdf"].meta["paperless-id"] == 42
    assert docs["42.pdf"].meta["paperless-title"] == "Receipt 42"
    assert docs["42.pdf"].meta["paperless-url"] == f"{URL}/documents/42"
    txn = by_narration(entries, "Bill paid with materials")
    assert txn.postings[1].meta["document-paperless-44"] == "44.jpg"


def test_a_statement_cited_by_a_transaction_goes_under_the_asserted_account(
    write_ledger, tmp_path
):
    make_cache(tmp_path / "cache", {43: ("43.pdf", b"%PDF-", "2026-03-13")})
    body = """
2026-03-10 * "Card" "Payment"
  paperless: 43
  Liabilities:Card          50.00 USD
  Assets:Bank

2026-03-14 balance Liabilities:Card   50.00 USD
  paperless: 43
"""
    entries, errors, _ = load(write_ledger(body, {"cache": "cache"}))
    assert errors == []
    assert [d.account for d in entries if isinstance(d, data.Document)] == [
        "Liabilities:Card"
    ]


def test_documents_follow_renamed_root_accounts(tmp_path):
    make_cache(tmp_path / "cache", {42: ("42.pdf", b"%PDF-", "2026-03-07")})
    path = tmp_path / "livres.beancount"
    path.write_text("""plugin "beancount_paperless" "{'cache': 'cache'}"
option "name_expenses" "Depenses"
option "name_liabilities" "Passifs"
2026-01-01 open Passifs:Carte
2026-01-01 open Depenses:Materiel
2026-03-07 * "Quincaillerie" "Cable"
  paperless: 42
  Passifs:Carte         -64.98 EUR
  Depenses:Materiel
""")
    entries, errors, _ = load(path)
    assert errors == []
    assert documents(entries)["42.pdf"].account == "Depenses:Materiel"


def test_a_document_is_never_dated_before_its_account_opens(write_ledger, tmp_path):
    make_cache(tmp_path / "cache", {42: ("42.pdf", b"%PDF-", "2025-12-20")})
    entries, errors, _ = load(write_ledger(RECEIPT, {"cache": "cache"}))
    assert errors == []
    assert documents(entries)["42.pdf"].date == dt.date(2026, 1, 1)


def test_a_stale_cache_is_an_error(write_ledger, tmp_path):
    make_cache(
        tmp_path / "cache",
        {
            42: ("42.pdf", b"%PDF-", "2026-03-07"),
            43: ("43.pdf", b"%PDF-", "2026-03-07"),
        },
    )
    (tmp_path / "cache" / "43.pdf").unlink()
    body = RECEIPT + RECEIPT.replace("42", "43") + RECEIPT.replace("42", "99")
    entries, errors, _ = load(write_ledger(body, {"cache": "cache"}))
    found = messages(errors)
    assert any("Paperless 99 is not in the cache" in m for m in found)
    assert any("Paperless 43's file is gone from the cache" in m for m in found)
    assert list(documents(entries)) == ["42.pdf"]


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions that bind"
)
def test_a_cached_file_that_cannot_be_reached_fails_that_citation_only(
    write_ledger, tmp_path, monkeypatch
):
    make_cache(
        tmp_path / "cache",
        {
            42: ("42.pdf", b"%PDF-", "2026-03-07"),
            43: ("43.pdf", b"%PDF-", "2026-03-07"),
        },
    )
    shut = tmp_path / "shut"  # a link into a folder the reader may not search
    shut.mkdir()
    (tmp_path / "cache" / "43.pdf").rename(shut / "43.pdf")
    (tmp_path / "cache" / "43.pdf").symlink_to(shut / "43.pdf")
    exists = Path.exists

    def as_before_3_13(self, *args, **kwargs):  # Path.exists raised on EACCES
        try:
            os.stat(self)
        except PermissionError:
            raise
        except OSError:
            pass
        return exists(self, *args, **kwargs)

    monkeypatch.setattr(Path, "exists", as_before_3_13)
    shut.chmod(0)
    try:
        entries, errors, _ = load(
            write_ledger(RECEIPT + RECEIPT.replace("42", "43"), {"cache": "cache"})
        )
    finally:
        shut.chmod(0o700)
    assert not crashed(errors)
    assert list(documents(entries)) == ["42.pdf"]
    assert any("Paperless 43's file" in m for m in messages(errors))


def test_cited_and_registered_is_an_error_before_sync_too(write_ledger, tmp_path):
    make_cache(tmp_path / "cache", {})
    body = RECEIPT + '2026-02-19 custom "paperless-uncited" 42 Expenses:Materials "x"\n'
    _, errors, _ = load(write_ledger(body, {"cache": "cache"}))
    assert "Paperless 42 is registered as uncited, but an entry cites it" in messages(
        errors
    )


def test_no_index_judges_nothing(write_ledger):
    body = RECEIPT.replace("paperless: 42", "paperless: 99")
    entries, errors, _ = load(write_ledger(body, {"cache": "nowhere", "url": URL}))
    assert errors == []
    assert (
        by_narration(entries, "Cable and connectors")
        .meta["paperless-url"]
        .endswith("/99")
    )


AUTO_ACCOUNTS = "beancount.plugins.auto_accounts"


@pytest.mark.parametrize("cached", [False, True], ids=["link mode", "copy mode"])
@pytest.mark.parametrize("order", ["before", "after"])
def test_a_registration_under_an_account_opened_automatically(
    write_ledger, tmp_path, order, cached
):
    # Dated before the account is first used.
    make_cache(tmp_path / "cache", {43: ("43.pdf", b"%PDF-", "2026-03-01")})
    body = """
2026-03-07 * "Phone company" "March"
  Expenses:Phone  40.00 USD
  Liabilities:New

2026-03-13 custom "paperless-uncited" 43 Liabilities:New "statement"
"""
    config = {"url": URL, **({"cache": "cache"} if cached else {})}
    after = [AUTO_ACCOUNTS] if order == "after" else []
    path = write_ledger(body, config, *after)
    if order == "before":
        path.write_text(f'plugin "{AUTO_ACCOUNTS}"\n' + path.read_text())
    entries, errors, _ = load(path)
    assert messages(errors) == []
    documents = [e for e in entries if isinstance(e, data.Document)]
    assert [d.account for d in documents] == ["Liabilities:New"] * cached


@pytest.mark.parametrize("after", [[], [AUTO_ACCOUNTS]], ids=["alone", "auto_accounts"])
def test_a_registration_under_an_account_nothing_uses_is_an_error(write_ledger, after):
    body = '2026-03-13 custom "paperless-uncited" 43 Liabilities:Crad "typo"\n'
    _, errors, _ = load(write_ledger(body, {"url": URL}, *after))
    assert any("neither opens nor uses" in m for m in messages(errors))


def test_a_document_is_made_only_where_its_entry_has_an_account(write_ledger, tmp_path):
    make_cache(
        tmp_path / "cache",
        {doc: (f"{doc}.pdf", b"%PDF-", "2026-03-14") for doc in (42, 43, 44)},
    )
    body = """
2026-03-14 event "place" "here"
  paperless: 42
2026-03-14 commodity USD
  paperless: 43
2026-03-14 note Liabilities:Card "here"
  paperless: 44
"""
    path = write_ledger(body, {"cache": "cache", "url": URL})
    entries, errors, _ = load(path)
    assert errors == []
    links = {e.meta["paperless-url"] for e in entries if "paperless" in (e.meta or {})}
    assert links == {f"{URL}/documents/{doc}" for doc in (42, 43, 44)}
    documents = [e for e in entries if isinstance(e, data.Document)]
    assert [Path(d.filename).name for d in documents] == ["44.pdf"]
    assert documents[0].account == "Liabilities:Card"


def test_a_citation_not_synced_yet_still_links_to_paperless(write_ledger, tmp_path):
    make_cache(tmp_path / "cache", {42: ("42.pdf", b"%PDF-", "2026-02-13")})
    body = """
2026-03-07 * "Hardware store" "Cable"
  paperless: 97
  Expenses:Materials        64.98 USD
    paperless: 98
  Liabilities:Card

2026-03-13 custom "paperless-uncited" 99 Liabilities:Card "statement"
"""
    path = write_ledger(body, {"cache": "cache", "url": URL})
    entries, errors, _ = load(path)
    txn = by_narration(entries, "Cable")
    register = next(e for e in entries if isinstance(e, data.Custom))
    assert txn.meta["paperless-url"] == f"{URL}/documents/97"
    assert txn.postings[0].meta["paperless-url"] == f"{URL}/documents/98"
    assert register.meta["paperless-url"] == f"{URL}/documents/99"
    # Nothing to open here yet, and each is still an error sync mends.
    assert not [e for e in entries if isinstance(e, data.Document)]
    assert not [k for k in txn.meta if k.startswith("document-")]
    assert len([m for m in messages(errors) if "is not in the cache" in m]) == 3


def test_the_register(write_ledger, tmp_path):
    make_cache(
        tmp_path / "cache",
        {
            43: ("43.pdf", b"%PDF-", "2026-02-13"),
            45: ("45.pdf", b"%PDF-", "2026-02-18"),
            42: ("42.pdf", b"%PDF-", "2026-03-07"),
            46: ("46.pdf", b"%PDF-", "2026-02-21"),
        },
    )
    body = (
        RECEIPT
        + """
2026-02-13 custom "paperless-uncited" 43 Liabilities:Card "statement; no assertion"
2026-02-18 custom "paperless-uncited" 45 "paid on a card this ledger does not carry"
2026-02-19 custom "paperless-uncited" 42 Expenses:Materials "cited after all"
2026-02-20 custom "paperless-uncited" "x" Expenses:Materials "typo"
2026-02-21 custom "paperless-uncited" 46 Liabilities:Crad "typo in the account"
"""
    )
    path = write_ledger(body, {"cache": "cache", "url": URL})
    entries, errors, _ = load(path)
    found = {e.message: e.source["lineno"] for e in errors}
    assert found == {
        "Paperless 42 is registered as uncited, but an entry cites it": line_of(
            path, "cited after all"
        ),
        'custom "paperless-uncited" "x" is not a Paperless document ID, which is a '
        "bare whole number": line_of(path, '"typo"'),
        "Paperless 46 is registered under Liabilities:Crad, which the ledger neither opens nor uses": line_of(
            path, "typo in the account"
        ),
    }
    uncited = [
        d for d in entries if isinstance(d, data.Document) and "uncited" in d.tags
    ]
    assert [(d.account, Path(d.filename).name) for d in uncited] == [
        ("Liabilities:Card", "43.pdf")
    ]
    register = next(
        e for e in entries if isinstance(e, data.Custom) and e.values[0].value == 43
    )
    assert register.meta["paperless-url"] == f"{URL}/documents/43"
    # No document key: linked, Fava would tag it #linked and its journal hide it
    assert not [k for k in register.meta if k.startswith("document")]


# Never a crash

NASTY_INDEXES = [
    {"documents": {"42": {}}},
    {"documents": {"42": None}},
    {"documents": {"42": "42.pdf"}},
    {"documents": {"42": {"file": 5}}},
    {"documents": {"42": {"file": ""}}},
    {"documents": {"42": {"file": "../books.beancount"}}},
    {"documents": {"42": {"file": "43.pdf"}}},
    {"documents": {"42": {"file": "42.pdf", "created": 7, "title": ["x"]}}},
    {"documents": {"x": {"file": "42.pdf"}}},
    {"documents": []},
    [],
    "not json at all",
]


@pytest.mark.parametrize("index", NASTY_INDEXES)
def test_a_malformed_index_never_crashes_the_plugin(write_ledger, tmp_path, index):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "42.pdf").write_bytes(b"%PDF-")
    (cache / "index.json").write_text(
        index if isinstance(index, str) else json.dumps(index)
    )
    entries, errors, _ = load(write_ledger(RECEIPT, {"cache": "cache"}))
    assert not crashed(errors)
    for d in documents(entries).values():
        assert Path(d.filename).parent == cache  # nothing outside the cache


def test_an_index_names_a_file_whole_or_not_at_all(tmp_path):
    documents = {"42": {"file": "42.pdf\n"}, "43": {"file": "43.pdf"}}
    (tmp_path / "index.json").write_text(json.dumps({"documents": documents}))
    assert list(cache_.load(tmp_path)) == ["43"]


def test_a_key_is_a_citation_key_whole_or_not_at_all():
    # No ledger can write a key ending in a newline; a plugin run before this
    # one can.
    entry = SimpleNamespace(meta={"paperless\n": 42, "paperless2\n": 43})
    assert citations([entry]) == []
    assert near_misses([entry]) == []


@pytest.mark.parametrize(
    "body, config",
    [
        ('2026-02-13 custom "paperless-uncited"\n', {"url": URL}),
        (RECEIPT, "{[1]: 2}"),
        (RECEIPT, "{'url': " + "'" + URL + "', 'cache': 5}"),
        (RECEIPT, "__import__('os')"),
        ('2026-03-07 event "place" "here"\n  paperless: 42\n', {"url": URL}),
        (
            '2026-03-07 note Expenses:Materials "a note"\n  paperless: 42\n',
            {"url": URL},
        ),
    ],
)
def test_odd_ledgers_and_configs_never_crash_the_plugin(write_ledger, body, config):
    if isinstance(config, str):
        path = write_ledger(body, None)
        path.write_text(f'plugin "beancount_paperless" "{config}"\n' + path.read_text())
    else:
        path = write_ledger(body, config)
    _, errors, _ = load(path)
    assert not crashed(errors)


# Fava


def test_fava_opens_the_right_document_for_each_citation(write_ledger, tmp_path):
    fava_core = pytest.importorskip("fava.core")
    from fava.beans.funcs import hash_entry

    make_cache(
        tmp_path / "cache",
        {
            42: ("42.pdf", b"%PDF-1", "2026-03-07"),
            43: ("43.pdf", b"%PDF-2", "2026-03-07"),
            44: ("44.jpg", b"\xff\xd8\xff", "2026-03-08"),
            45: ("45.pdf", b"%PDF-4", "2026-03-09"),
        },
    )
    body = """
2026-03-07 * "Store" "Entry and posting cite different documents"
  paperless: 42
  Expenses:Materials        64.98 USD
    paperless: 43
  Liabilities:Card

2026-03-08 * "Store" "Posting citation"
  Expenses:Materials         5.00 USD
    paperless: 44
  Liabilities:Card

2026-03-09 custom "paperless-uncited" 45 Liabilities:Card "statement"
"""
    path = write_ledger(body, {"cache": "cache"}, "fava.plugins.link_documents")
    fava = fava_core.FavaLedger(str(path))
    assert fava.errors == []
    opened = {}
    for entry in fava.all_entries:
        if isinstance(entry, data.Transaction):
            metas = [entry.meta] + [p.meta or {} for p in entry.postings]
            for key in {
                k for meta in metas for k in meta if k.startswith("document-paperless-")
            }:
                file = fava.statement_path(hash_entry(entry), key)
                opened[key] = Path(file).read_bytes()
            assert any(link.startswith("dok-") for link in entry.links)
    assert opened == {
        "document-paperless-42": b"%PDF-1",
        "document-paperless-43": b"%PDF-2",
        "document-paperless-44": b"\xff\xd8\xff",
    }
    shown = {Path(d.filename).name: d.tags for d in fava.all_entries_by_type.Document}
    assert all(
        "linked" in shown[f"{doc}.{ext}"]
        for doc, ext in ((42, "pdf"), (43, "pdf"), (44, "jpg"))
    )
    # A registered document is not linked, so the journal shows it under its account
    assert shown["45.pdf"] == {"paperless", "uncited"}
