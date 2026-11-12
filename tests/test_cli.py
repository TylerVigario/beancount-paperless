"""sync, lock and check, against the fake Paperless."""

from __future__ import annotations

import hashlib
import json
import os

import pytest

from beancount_paperless.cli import main

BODY = """
2026-03-07 * "Hardware store" "Cable"
  paperless: 42
  Expenses:Materials        64.98 USD
  Liabilities:Card

2026-03-13 custom "paperless-uncited" 43 Liabilities:Card "statement"
"""


@pytest.fixture
def setup(paperless, token, write_ledger, tmp_path):
    paperless.add(42, b"%PDF-receipt", filename="Receipt.PDF")
    paperless.add(43, b"%PDF-statement", title="Statement", created="2026-03-13")

    def make(**config):
        return write_ledger(BODY, {"url": paperless.url, "cache": "cache", **config})

    return make


def index(tmp_path):
    return json.loads((tmp_path / "cache" / "index.json").read_text())["documents"]


def test_sync_copies_what_is_cited(setup, paperless, tmp_path, capsys):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    assert (tmp_path / "cache" / "42.pdf").read_bytes() == b"%PDF-receipt"
    assert (tmp_path / "cache" / "43.pdf").read_bytes() == b"%PDF-statement"
    assert index(tmp_path)["43"] == {
        "title": "Statement", "created": "2026-03-13", "file": "43.pdf",
        "checksum": hashlib.sha256(b"%PDF-statement").hexdigest()}
    assert "2 fetched" in capsys.readouterr().out

    paperless.requests.clear()
    assert main(["sync", str(ledger)]) == 0
    assert not [r for r in paperless.requests if "/download/" in r]
    assert "2 unchanged" in capsys.readouterr().out


def test_sync_drops_what_is_no_longer_cited(setup, tmp_path, write_ledger, paperless):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    write_ledger(BODY.split("2026-03-13")[0], {"url": paperless.url, "cache": "cache"})
    assert main(["sync", str(ledger)]) == 0
    assert not (tmp_path / "cache" / "43.pdf").exists()
    assert set(index(tmp_path)) == {"42"}


def test_sync_refuses_a_download_that_does_not_match(setup, paperless, tmp_path, capsys):
    paperless.documents[42]["checksum"] = "f" * 64
    assert main(["sync", str(setup())]) == 1
    assert not (tmp_path / "cache" / "42.pdf").exists()
    assert "does not match" in capsys.readouterr().err


def test_sync_reports_a_document_paperless_lacks(setup, paperless, tmp_path, capsys):
    del paperless.documents[43]
    assert main(["sync", str(setup())]) == 1
    assert "Paperless 43: no such document" in capsys.readouterr().err
    assert (tmp_path / "cache" / "42.pdf").exists()


def test_sync_links_to_originals_on_the_same_machine(setup, paperless, tmp_path):
    originals = tmp_path / "originals"
    originals.mkdir()
    (originals / "0000042.PDF").write_bytes(b"%PDF-receipt")
    (originals / "0000043.pdf").write_bytes(b"%PDF-statement")
    assert main(["sync", str(setup(originals=str(originals)))]) == 0
    link = tmp_path / "cache" / "42.pdf"
    assert link.is_symlink() and os.readlink(link) == str(originals / "0000042.PDF")
    assert not [r for r in paperless.requests if "/download/" in r]


def test_sync_takes_the_archive_when_asked(setup, paperless, tmp_path):
    paperless.add(42, b"\xff\xd8photo", filename="photo.jpg", archive=b"%PDF-archive")
    assert main(["sync", str(setup(version="archive"))]) == 0
    assert (tmp_path / "cache" / "42.pdf").read_bytes() == b"%PDF-archive"


def test_md5_checksums_from_older_paperless(setup, paperless, tmp_path):
    paperless.algorithm = hashlib.md5
    assert main(["sync", str(setup())]) == 0
    assert index(tmp_path)["42"]["checksum"] == hashlib.md5(b"%PDF-receipt").hexdigest()


def test_lock_then_check(setup, paperless, tmp_path, capsys):
    ledger = setup(lock="paperless.lock")
    assert main(["check", str(ledger)]) == 1
    assert "cited but not locked" in capsys.readouterr().err

    assert main(["lock", str(ledger)]) == 0
    rows = [line for line in (tmp_path / "paperless.lock").read_text().splitlines()
            if not line.startswith("#")]
    assert rows == [f"42\t{hashlib.sha256(b'%PDF-receipt').hexdigest()}\tReceipt",
                    f"43\t{hashlib.sha256(b'%PDF-statement').hexdigest()}\tStatement"]
    assert main(["check", str(ledger)]) == 0

    paperless.documents[42]["original"] = b"%PDF-replaced"
    assert main(["check", str(ledger)]) == 1
    assert "holds a different file" in capsys.readouterr().err
    assert main(["lock", str(ledger)]) == 0
    assert main(["check", str(ledger)]) == 1
    assert main(["lock", "--accept", "42", str(ledger)]) == 0
    assert main(["check", str(ledger)]) == 0


def test_check_without_a_lock_proves_existence(setup, paperless, capsys):
    ledger = setup()
    assert main(["check", str(ledger)]) == 0
    del paperless.documents[42]
    assert main(["check", str(ledger)]) == 1
    assert "Paperless 42: no such document" in capsys.readouterr().err


def test_no_token_is_said_plainly(setup, monkeypatch, capsys):
    monkeypatch.delenv("BEANCOUNT_PAPERLESS_TOKEN")
    assert main(["sync", str(setup())]) == 2
    assert "no Paperless API token" in capsys.readouterr().err


def test_token_file_is_read_and_never_printed(setup, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("BEANCOUNT_PAPERLESS_TOKEN")
    (tmp_path / "token").write_text("test-token\n")
    assert main(["sync", str(setup(token_file="token"))]) == 0
    captured = capsys.readouterr()
    assert "test-token" not in captured.out + captured.err


def test_a_wrong_token_fails_without_echoing_it(setup, monkeypatch, capsys):
    monkeypatch.setenv("BEANCOUNT_PAPERLESS_TOKEN", "wrong-secret")
    assert main(["sync", str(setup())]) == 1
    captured = capsys.readouterr()
    assert "wrong-secret" not in captured.out + captured.err
