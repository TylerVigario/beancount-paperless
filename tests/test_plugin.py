"""The plugin, against invented ledgers and a hand-made cache."""

from __future__ import annotations

import json
from pathlib import Path

from beancount import loader
from beancount.core import data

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


def make_cache(directory, documents):
    """A cache as sync would leave it: {id: (file name, bytes, created)}."""
    directory.mkdir(parents=True, exist_ok=True)
    index = {}
    for doc, (name, body, created) in documents.items():
        (directory / name).write_bytes(body)
        index[str(doc)] = {"title": "Receipt", "created": created, "file": name,
                           "checksum": "0" * 64}
    (directory / "index.json").write_text(json.dumps({"documents": index}))


def by_narration(entries, narration):
    return next(e for e in entries
                if isinstance(e, data.Transaction) and e.narration == narration)


def test_no_configuration_is_an_error(write_ledger):
    path = write_ledger(RECEIPT, None)
    path.write_text('plugin "beancount_paperless"\n' + path.read_text())
    _, errors, _ = load(path)
    assert any("needs a configuration" in m for m in messages(errors))


def test_unknown_key_and_bad_url_are_errors(write_ledger):
    _, errors, _ = load(write_ledger(RECEIPT, {"url": URL, "cahce": "x"}))
    assert any("unknown configuration keys: cahce" in m for m in messages(errors))
    _, errors, _ = load(write_ledger(RECEIPT, {"url": "paperless.local"}))
    assert any("'url' must be" in m for m in messages(errors))


def test_link_mode_adds_a_link_and_nothing_else(write_ledger):
    entries, errors, _ = load(write_ledger(RECEIPT, {"url": URL + "/"}))
    assert errors == []
    txn = by_narration(entries, "Cable and connectors")
    assert txn.meta["paperless-url"] == f"{URL}/documents/42"
    assert "document-paperless" not in txn.meta
    assert not [e for e in entries if isinstance(e, data.Document)]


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


def test_malformed_ids_are_errors_not_crashes(write_ledger):
    body = """
2026-03-08 * "Store" "Bad"
  paperless: "42"
  paperless-2: TRUE
  paperless-3: 4.5
  Expenses:Materials        10.00 USD
  Liabilities:Card
"""
    _, errors, _ = load(write_ledger(body, {"url": URL}))
    found = messages(errors)
    assert any('paperless: "42" is not a Paperless document ID' in m for m in found)
    assert any("paperless-2: True is not" in m for m in found)
    assert any("paperless-3: 4.5 is not" in m for m in found)


def test_an_existing_document_key_is_kept(write_ledger, tmp_path):
    make_cache(tmp_path / "cache", {42: ("42.pdf", b"%PDF-", "2026-03-07")})
    body = RECEIPT.replace("  paperless: 42\n", '  document: "scan.pdf"\n  paperless: 42\n')
    entries, _, _ = load(write_ledger(body, {"cache": "cache"}))
    txn = by_narration(entries, "Cable and connectors")
    assert txn.meta["document"] == "scan.pdf"
    assert txn.meta["document-paperless"] == "42.pdf"


def test_cache_mode_makes_documents_under_the_right_accounts(write_ledger, tmp_path):
    make_cache(tmp_path / "cache", {
        42: ("42.pdf", b"%PDF-", "2026-03-06"),
        43: ("43.pdf", b"%PDF-", "2026-03-13"),
        44: ("44.jpg", b"\xff\xd8", "2026-03-08"),
    })
    body = RECEIPT + """
2026-03-14 balance Liabilities:Card   -89.98 USD
  paperless: 43

2026-03-08 * "Phone company" "Bill paid with materials"
  Expenses:Phone            20.00 USD
  Expenses:Materials         5.00 USD
    paperless: 44
  Liabilities:Card
"""
    entries, errors, _ = load(write_ledger(body, {"cache": "cache"}))
    assert errors == []
    docs = {d.filename.rsplit("/", 1)[1]: d for d in entries if isinstance(d, data.Document)}
    assert docs["42.pdf"].account == "Expenses:Materials"
    assert str(docs["42.pdf"].date) == "2026-03-06"
    assert docs["43.pdf"].account == "Liabilities:Card"
    assert docs["44.jpg"].account == "Expenses:Materials"
    assert all(d.tags == {"paperless"} for d in docs.values())
    txn = by_narration(entries, "Bill paid with materials")
    assert txn.postings[1].meta["document-paperless"] == "44.jpg"


def test_a_statement_cited_by_a_transaction_goes_under_the_asserted_account(
        write_ledger, tmp_path):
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
    assert [d.account for d in entries if isinstance(d, data.Document)] == ["Liabilities:Card"]


def test_an_id_the_cache_lacks_is_an_error(write_ledger, tmp_path):
    make_cache(tmp_path / "cache", {42: ("42.pdf", b"%PDF-", "2026-03-07")})
    body = RECEIPT.replace("paperless: 42", "paperless: 99")
    _, errors, _ = load(write_ledger(body, {"cache": "cache"}))
    assert any("Paperless 99 is not in the cache" in m for m in messages(errors))


def test_no_index_judges_nothing(write_ledger):
    body = RECEIPT.replace("paperless: 42", "paperless: 99")
    entries, errors, _ = load(write_ledger(body, {"cache": "nowhere", "url": URL}))
    assert errors == []
    assert by_narration(entries, "Cable and connectors").meta["paperless-url"].endswith("/99")


def test_a_missing_file_shows_nothing_and_says_nothing(write_ledger, tmp_path):
    make_cache(tmp_path / "cache", {42: ("42.pdf", b"%PDF-", "2026-03-07")})
    (tmp_path / "cache" / "42.pdf").unlink()
    entries, errors, _ = load(write_ledger(RECEIPT, {"cache": "cache"}))
    assert errors == []
    assert not [e for e in entries if isinstance(e, data.Document)]


def test_the_register(write_ledger, tmp_path):
    make_cache(tmp_path / "cache", {
        43: ("43.pdf", b"%PDF-", "2026-02-13"),
        45: ("45.pdf", b"%PDF-", "2026-02-18"),
        42: ("42.pdf", b"%PDF-", "2026-03-07"),
    })
    body = RECEIPT + """
2026-02-13 custom "paperless-uncited" 43 Liabilities:Card "statement; no assertion"
2026-02-18 custom "paperless-uncited" 45 "paid on a card this ledger does not carry"
2026-02-19 custom "paperless-uncited" 42 Expenses:Materials "cited after all"
2026-02-20 custom "paperless-uncited" "x" Expenses:Materials "typo"
"""
    entries, errors, _ = load(write_ledger(body, {"cache": "cache", "url": URL}))
    found = messages(errors)
    assert any("Paperless 42 is registered as uncited, but an entry cites it" in m for m in found)
    assert any('custom "paperless-uncited" "x" is not' in m for m in found)
    uncited = [d for d in entries if isinstance(d, data.Document) and "uncited" in d.tags]
    assert [(d.account, d.filename.rsplit("/", 1)[1]) for d in uncited] == [
        ("Liabilities:Card", "43.pdf")]
    register = [e for e in entries if isinstance(e, data.Custom) and e.values[0].value == 43]
    assert register[0].meta["paperless-url"] == f"{URL}/documents/43"


def test_fava_opens_and_links_each_document(write_ledger, tmp_path):
    from fava.beans.funcs import hash_entry
    from fava.core import FavaLedger

    make_cache(tmp_path / "cache", {
        42: ("42.pdf", b"%PDF-1", "2026-03-07"),
        44: ("44.jpg", b"\xff\xd8\xff", "2026-03-08"),
    })
    body = RECEIPT + """
2026-03-08 * "Store" "Posting citation"
  Expenses:Materials         5.00 USD
    paperless: 44
  Liabilities:Card
"""
    path = write_ledger(body, {"cache": "cache"})
    lines = path.read_text().splitlines(keepends=True)
    path.write_text(lines[0] + 'plugin "fava.plugins.link_documents"\n' + "".join(lines[1:]))
    fava = FavaLedger(str(path))
    assert fava.errors == []
    opened = {}
    for entry in fava.all_entries:
        if isinstance(entry, data.Transaction) and entry.narration in (
                "Cable and connectors", "Posting citation"):
            file = fava.statement_path(hash_entry(entry), "document-paperless")
            opened[entry.narration] = Path(file).read_bytes()
            assert any(link.startswith("dok-") for link in entry.links)
    assert opened == {"Cable and connectors": b"%PDF-1", "Posting citation": b"\xff\xd8\xff"}
    assert all("linked" in d.tags for d in fava.all_entries_by_type.Document)
