"""sync, lock and check, against the fake Paperless."""

from __future__ import annotations

import hashlib
import json
import os
from http.server import BaseHTTPRequestHandler

import pytest
from conftest import serve

from beancount_paperless.cli import main

BODY = """
2026-03-07 * "Hardware store" "Cable"
  paperless: 42
  Expenses:Materials        64.98 USD
  Liabilities:Card

2026-03-13 custom "paperless-uncited" 43 Liabilities:Card "statement"
"""


@pytest.fixture
def setup(paperless, token, write_ledger):
    paperless.add(42, b"%PDF-receipt", filename="Receipt.PDF")
    paperless.add(43, b"%PDF-statement", title="Statement", created="2026-03-13")

    def make(body: str = BODY, **config):
        return write_ledger(body, {"url": paperless.url, "cache": "cache", **config})

    return make


def index(tmp_path):
    return json.loads((tmp_path / "cache" / "index.json").read_text())["documents"]


def sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def lock_rows(tmp_path):
    return [line for line in (tmp_path / "paperless.lock").read_text().splitlines()
            if not line.startswith("#")]


# sync

def test_sync_copies_what_is_cited(setup, paperless, tmp_path, capsys):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    assert (tmp_path / "cache" / "42.pdf").read_bytes() == b"%PDF-receipt"
    assert (tmp_path / "cache" / "43.pdf").read_bytes() == b"%PDF-statement"
    assert index(tmp_path)["43"] == {
        "title": "Statement", "created": "2026-03-13", "file": "43.pdf",
        "checksum": sha(b"%PDF-statement")}
    assert "2 fetched" in capsys.readouterr().out
    assert not [p for p in (tmp_path / "cache").iterdir() if p.name.endswith(".tmp")]

    os.utime(ledger, (0, 0))
    paperless.requests.clear()
    assert main(["sync", str(ledger)]) == 0
    assert not [r for r in paperless.requests if "/download/" in r]
    assert "2 unchanged" in capsys.readouterr().out
    assert ledger.stat().st_mtime == 0  # nothing changed, so the ledger is not touched


def test_sync_touches_the_ledger_when_the_cache_changes(setup, tmp_path):
    ledger = setup()
    os.utime(ledger, (0, 0))
    assert main(["sync", str(ledger)]) == 0
    assert ledger.stat().st_mtime > 0


def test_sync_drops_what_is_no_longer_cited_and_nothing_else(
        setup, tmp_path, write_ledger, paperless):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    (tmp_path / "cache" / "7.txt").write_text("someone else's")
    write_ledger(BODY.split("2026-03-13")[0], {"url": paperless.url, "cache": "cache"})
    assert main(["sync", str(ledger)]) == 0
    assert not (tmp_path / "cache" / "43.pdf").exists()
    assert (tmp_path / "cache" / "7.txt").exists()
    assert set(index(tmp_path)) == {"42"}


def test_sync_refuses_a_folder_that_is_not_a_cache(setup, tmp_path, capsys):
    ledger = setup(cache=".")
    (tmp_path / "2025.beancount").write_text("; a ledger file")
    assert main(["sync", str(ledger)]) == 2
    assert "point 'cache' at a folder of its own" in capsys.readouterr().err
    assert (tmp_path / "2025.beancount").exists()


def test_sync_never_writes_through_a_leftover_link(setup, tmp_path):
    ledger = setup()
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "index.json").write_text('{"documents": {}}')
    victim = tmp_path / "victim"
    victim.write_bytes(b"untouched")
    (tmp_path / "cache" / ".42.pdf.tmp").symlink_to(victim)
    assert main(["sync", str(ledger)]) == 0
    assert victim.read_bytes() == b"untouched"


def test_sync_refuses_a_download_that_does_not_match(setup, paperless, tmp_path, capsys):
    paperless.documents[42]["versions"][0]["checksum"] = "f" * 64
    assert main(["sync", str(setup())]) == 1
    assert not (tmp_path / "cache" / "42.pdf").exists()
    assert "does not match" in capsys.readouterr().err


@pytest.mark.parametrize("arrange, expected", [
    (lambda p: p.documents.pop(43), "Paperless 43: no such document"),
    (lambda p: p.forbidden.add(43), "Paperless 43: exists, but this token may not see it"),
])
def test_sync_says_why_a_document_is_unavailable(setup, paperless, tmp_path, capsys,
                                                 arrange, expected):
    arrange(paperless)
    assert main(["sync", str(setup())]) == 1
    assert expected in capsys.readouterr().err
    assert (tmp_path / "cache" / "42.pdf").exists()


def test_a_cited_id_merged_into_another_document_is_named(setup, paperless, capsys):
    paperless.add_version(42, 43, b"%PDF-statement")
    del paperless.documents[43]
    assert main(["sync", str(setup())]) == 1
    assert "Paperless 43: is now a version of Paperless 42; cite that" in capsys.readouterr().err


def test_sync_keeps_its_copy_of_a_document_it_cannot_fetch_now(setup, paperless, tmp_path):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    paperless.forbidden.add(43)
    assert main(["sync", str(ledger)]) == 1
    assert (tmp_path / "cache" / "43.pdf").exists()
    assert "43" in index(tmp_path)


def test_sync_links_to_originals_on_the_same_machine(setup, paperless, tmp_path):
    originals = tmp_path / "originals"
    originals.mkdir()
    (originals / "0000042.PDF").write_bytes(b"%PDF-receipt")
    paperless.documents[43]["versions"][0]["media"] = False  # Paperless left it unnamed
    assert main(["sync", str(setup(originals=str(originals)))]) == 0
    link = tmp_path / "cache" / "42.pdf"
    assert link.is_symlink() and os.readlink(link) == str(originals / "0000042.PDF")
    assert (tmp_path / "cache" / "43.pdf").read_bytes() == b"%PDF-statement"
    assert [r for r in paperless.requests if "/download/" in r] == [
        "/api/documents/43/download/?original=true"]


def test_sync_replaces_a_file_whose_extension_changed(setup, paperless, tmp_path):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    paperless.documents[42]["versions"][0].update(original=b"\xff\xd8photo",
                                                  filename="photo.jpg")
    assert main(["sync", str(ledger)]) == 0
    assert (tmp_path / "cache" / "42.jpg").exists()
    assert not (tmp_path / "cache" / "42.pdf").exists()


def test_sync_takes_the_archive_when_asked(setup, paperless, tmp_path):
    paperless.add(42, b"\xff\xd8photo", filename="photo.jpg", archive=b"%PDF-archive")
    assert main(["sync", str(setup(version="archive"))]) == 0
    assert (tmp_path / "cache" / "42.pdf").read_bytes() == b"%PDF-archive"


def test_md5_checksums_from_paperless_2(setup, paperless, tmp_path):
    paperless.v2 = True
    assert main(["sync", str(setup())]) == 0
    assert index(tmp_path)["42"]["checksum"] == hashlib.md5(b"%PDF-receipt").hexdigest()


# Refusing to run

def test_a_ledger_that_does_not_load_cleanly_is_refused(setup, tmp_path, capsys):
    ledger = setup(BODY + 'include "missing.beancount"\n', lock="paperless.lock")
    (tmp_path / "paperless.lock").write_text("# kept\n")
    assert main(["lock", str(ledger)]) == 2
    assert "fix those first" in capsys.readouterr().err
    assert (tmp_path / "paperless.lock").read_text() == "# kept\n"


def test_a_wrong_citation_is_refused(setup, capsys):
    assert main(["check", str(setup(BODY.replace("paperless: 42", 'paperless: "42"')))]) == 2
    err = capsys.readouterr().err
    assert 'paperless: "42" is not a Paperless document ID' in err


def test_a_wrong_token_is_said_once(setup, monkeypatch, capsys):
    monkeypatch.setenv("BEANCOUNT_PAPERLESS_TOKEN", "wrong-secret")
    assert main(["sync", str(setup())]) == 2
    captured = capsys.readouterr()
    assert captured.err.count("Paperless refused the token") == 1
    assert "wrong-secret" not in captured.out + captured.err


def test_a_wrong_address_is_said_once(setup, paperless, capsys):
    ledger = setup()
    ledger.write_text(ledger.read_text().replace(paperless.url, paperless.url + "/nothing"))
    assert main(["check", str(ledger)]) == 2
    assert "no Paperless API at" in capsys.readouterr().err


def test_no_token_is_said_plainly(setup, monkeypatch, capsys):
    monkeypatch.delenv("BEANCOUNT_PAPERLESS_TOKEN")
    assert main(["sync", str(setup())]) == 2
    assert "no Paperless API token" in capsys.readouterr().err


def test_token_file_is_read_and_never_printed(setup, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("BEANCOUNT_PAPERLESS_TOKEN", "")
    (tmp_path / "token").write_text("test-token\n")
    assert main(["sync", str(setup(token_file="token"))]) == 0
    captured = capsys.readouterr()
    assert "test-token" not in captured.out + captured.err


def test_the_token_does_not_follow_a_redirect(setup, paperless):
    seen = []

    class Elsewhere(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server, url = serve(Elsewhere)
    try:
        paperless.redirect = url
        assert main(["check", str(setup())]) == 2
    finally:
        server.shutdown()
        server.server_close()
    assert seen and seen == [None] * len(seen)


# lock and check

def test_lock_then_check(setup, paperless, tmp_path, capsys):
    ledger = setup(lock="paperless.lock")
    assert main(["check", str(ledger)]) == 1
    assert "cited but not locked" in capsys.readouterr().err

    assert main(["lock", str(ledger)]) == 0
    assert lock_rows(tmp_path) == [f"42\t42\tsha256:{sha(b'%PDF-receipt')}\tReceipt",
                                   f"43\t43\tsha256:{sha(b'%PDF-statement')}\tStatement"]
    assert main(["check", str(ledger)]) == 0


def test_check_tells_a_new_version_from_a_changed_or_deleted_one(
        setup, paperless, tmp_path, capsys):
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0

    paperless.add_version(42, 1042, b"%PDF-rotated")
    assert main(["check", str(ledger)]) == 1
    assert "Paperless 42: has a newer version than the one cited" in capsys.readouterr().err

    assert main(["lock", "--accept", "42", str(ledger)]) == 0
    assert lock_rows(tmp_path)[0].startswith("42\t1042\t")
    assert main(["check", str(ledger)]) == 0

    paperless.documents[42]["versions"].pop(0)  # the cited version is deleted
    assert main(["check", str(ledger)]) == 1
    assert "the version cited (1042) was deleted" in capsys.readouterr().err

    assert main(["lock", "--accept", "42", str(ledger)]) == 0
    paperless.documents[42]["versions"][0]["checksum"] = "e" * 64
    assert main(["check", str(ledger)]) == 1
    assert "holds a different file" in capsys.readouterr().err


def test_a_lock_made_on_paperless_2_survives_the_upgrade(setup, paperless, tmp_path, capsys):
    paperless.v2 = True
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    assert lock_rows(tmp_path)[0] == (
        f"42\t\tmd5:{hashlib.md5(b'%PDF-receipt').hexdigest()}\tReceipt")
    assert main(["check", str(ledger)]) == 0

    paperless.v2 = False  # Paperless 3: SHA-256, and versions
    assert main(["check", str(ledger)]) == 0
    paperless.documents[43]["versions"][0]["original"] = b"%PDF-replaced"
    assert main(["check", str(ledger)]) == 1
    assert "Paperless 43: holds a different file" in capsys.readouterr().err


def test_lock_accept_keeps_the_row_when_it_cannot_fetch(setup, paperless, tmp_path):
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    before = lock_rows(tmp_path)
    paperless.forbidden.add(42)
    assert main(["lock", "--accept", "42", str(ledger)]) == 1
    assert lock_rows(tmp_path) == before


def test_a_malformed_lock_is_named_not_a_traceback(setup, tmp_path, capsys):
    ledger = setup(lock="paperless.lock")
    (tmp_path / "paperless.lock").write_text("# header\n<<<<<<< HEAD\n")
    assert main(["check", str(ledger)]) == 2
    assert "paperless.lock:2: not a lock row" in capsys.readouterr().err


def test_check_without_a_lock_proves_existence(setup, paperless, capsys):
    ledger = setup()
    assert main(["check", str(ledger)]) == 0
    del paperless.documents[42]
    assert main(["check", str(ledger)]) == 1
    assert "Paperless 42: no such document" in capsys.readouterr().err
