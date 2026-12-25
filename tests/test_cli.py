"""sync, lock and check, against the fake Paperless."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest
from beancount.utils import encryption
from conftest import serve

from beancount_paperless import cache as cache_
from beancount_paperless import cli
from beancount_paperless.cli import main
from beancount_paperless.client import Paperless

BODY = """
2026-03-07 * "Hardware store" "Cable"
  paperless: 42
  Expenses:Materials        64.98 USD
  Liabilities:Card

2026-03-13 custom "paperless-uncited" 43 Liabilities:Card "statement"
"""

LATER = 2_000_000_000  # a time after any file a test writes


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
    return [
        line
        for line in (tmp_path / "paperless.lock").read_text().splitlines()
        if not line.startswith("#")
    ]


# sync


def test_sync_copies_what_is_cited(setup, paperless, tmp_path, capsys):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    assert (tmp_path / "cache" / "42.pdf").read_bytes() == b"%PDF-receipt"
    assert (tmp_path / "cache" / "43.pdf").read_bytes() == b"%PDF-statement"
    assert index(tmp_path)["43"] == {
        "title": "Statement",
        "created": "2026-03-13",
        "file": "43.pdf",
        "checksum": sha(b"%PDF-statement"),
    }
    assert "2 fetched" in capsys.readouterr().out
    assert not [p for p in (tmp_path / "cache").iterdir() if p.name.endswith(".tmp")]

    os.utime(ledger, (LATER, LATER))
    paperless.requests.clear()
    assert main(["sync", str(ledger)]) == 0
    assert not [r for r in paperless.requests if "/download/" in r]
    assert "2 unchanged" in capsys.readouterr().out
    assert (
        ledger.stat().st_mtime == LATER
    )  # nothing changed, so the ledger is not touched


def test_each_command_counts_cited_and_registered_apart(setup, tmp_path, capsys):
    ledger = setup(lock="paperless.lock")
    assert main(["sync", str(ledger)]) == 0
    assert main(["lock", str(ledger)]) == 0
    assert main(["check", str(ledger)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert [line.split(";")[0] for line in out] == [
        "sync: 1 cited and 1 registered",
        "lock: 1 cited and 1 registered",
        "check: 1 cited and 1 registered",
    ]


def test_sync_touches_the_ledger_when_the_cache_changes(setup, tmp_path):
    ledger = setup()
    os.utime(ledger, (0, 0))
    assert main(["sync", str(ledger)]) == 0
    assert ledger.stat().st_mtime > 0


def test_sync_drops_what_is_no_longer_cited_and_nothing_else(
    setup, tmp_path, write_ledger, paperless
):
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


@pytest.mark.parametrize(
    "theirs",
    [
        '{"pages": []}',
        '{"documents": {"intro": {"title": "Intro"}}}',
        '{"documents": {}, "version": 1}',
        '{"documents": {"42": {"file": "42.pdf"}}, "version": 1}',
    ],
)
def test_sync_refuses_a_folder_whose_index_json_is_not_a_cache(
    setup, tmp_path, capsys, theirs
):
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.json").write_text(theirs)
    (site / "42.pdf").write_bytes(b"someone else's")
    assert main(["sync", str(setup(cache="site"))]) == 2
    assert "point 'cache' at a folder of its own" in capsys.readouterr().err
    assert (site / "index.json").read_text() == theirs
    assert (site / "42.pdf").read_bytes() == b"someone else's"


@pytest.mark.parametrize("originals", [False, True])
def test_sync_never_replaces_a_file_it_did_not_put_there(
    setup, paperless, write_ledger, tmp_path, capsys, originals
):
    media = tmp_path / "media"
    media.mkdir()
    (media / "0000042.PDF").write_bytes(b"%PDF-receipt")
    (media / "0000043.pdf").write_bytes(b"%PDF-statement")
    config = {"originals": "media"} if originals else {}
    only_42 = write_ledger(
        BODY.split("2026-03-13")[0],
        {"url": paperless.url, "cache": "cache", **config},
    )
    assert main(["sync", str(only_42)]) == 0
    (tmp_path / "cache" / "43.pdf").write_bytes(b"someone else's")
    ledger = setup(**config)
    for _ in range(2):  # and no later sync takes it for its own
        assert main(["sync", str(ledger)]) == 1
        err = capsys.readouterr().err
        assert "FAIL Paperless 43: " in err and "move it out of the cache" in err
        assert (tmp_path / "cache" / "43.pdf").read_bytes() == b"someone else's"
        assert set(index(tmp_path)) == {"42"}
    (tmp_path / "cache" / "43.pdf").unlink()
    assert main(["sync", str(ledger)]) == 0
    assert (tmp_path / "cache" / "43.pdf").read_bytes() == b"%PDF-statement"


def test_sync_keeps_its_copy_when_the_new_name_is_someone_elses(
    setup, paperless, tmp_path, capsys
):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    (tmp_path / "cache" / "42.jpg").write_bytes(b"someone else's")
    paperless.documents[42]["versions"][0].update(
        original=b"\xff\xd8photo", filename="photo.jpg"
    )
    assert main(["sync", str(ledger)]) == 1
    assert "42.jpg" in capsys.readouterr().err
    assert (tmp_path / "cache" / "42.jpg").read_bytes() == b"someone else's"
    assert index(tmp_path)["42"]["file"] == "42.pdf"
    assert (tmp_path / "cache" / "42.pdf").read_bytes() == b"%PDF-receipt"


def test_sync_takes_up_what_a_run_killed_before_its_index_left(setup, tmp_path, capsys):
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "index.json").write_text('{"documents": {}}')
    (tmp_path / "cache" / "42.pdf").write_bytes(b"%PDF-receipt")
    assert main(["sync", str(setup())]) == 0
    assert "1 fetched, 0 linked, 1 unchanged" in capsys.readouterr().out
    assert set(index(tmp_path)) == {"42", "43"}


def test_sync_mends_a_file_of_its_own_that_was_changed(setup, tmp_path):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    (tmp_path / "cache" / "42.pdf").write_bytes(b"cut sho")
    assert main(["sync", str(ledger)]) == 0
    assert (tmp_path / "cache" / "42.pdf").read_bytes() == b"%PDF-receipt"


def test_sync_never_writes_through_a_leftover_link(setup, tmp_path):
    ledger = setup()
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "index.json").write_text('{"documents": {}}')
    victim = tmp_path / "victim"
    victim.write_bytes(b"untouched")
    (tmp_path / "cache" / ".42.pdf.tmp").symlink_to(victim)
    (tmp_path / "cache" / ".index.json.tmp").symlink_to(victim)
    assert main(["sync", str(ledger)]) == 0
    assert victim.read_bytes() == b"untouched"
    assert not (tmp_path / "cache" / "index.json").is_symlink()


def stop_at(monkeypatch, stopped):
    """Stop sync, as Ctrl-C does, when it comes to a document."""
    fetch = cli.fetch

    def interrupted(paperless, cfg, doc, *args):
        if doc == stopped:
            raise KeyboardInterrupt
        return fetch(paperless, cfg, doc, *args)

    monkeypatch.setattr(cli, "fetch", interrupted)


def test_an_interrupted_sync_leaves_a_cache_the_next_one_takes_up(
    setup, tmp_path, monkeypatch
):
    ledger = setup()
    with monkeypatch.context() as m:
        stop_at(m, 43)
        with pytest.raises(KeyboardInterrupt):
            main(["sync", str(ledger)])
    assert set(index(tmp_path)) == {"42"}  # what it had, so the folder is still a cache
    assert main(["sync", str(ledger)]) == 0
    assert set(index(tmp_path)) == {"42", "43"}


def test_an_interrupted_sync_removes_the_file_it_replaced(
    setup, paperless, tmp_path, monkeypatch
):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    paperless.documents[42]["versions"][0].update(
        original=b"\xff\xd8photo", filename="photo.jpg"
    )
    with monkeypatch.context() as m:
        stop_at(m, 43)
        with pytest.raises(KeyboardInterrupt):
            main(["sync", str(ledger)])
    names = {p.name for p in (tmp_path / "cache").iterdir()}
    assert names == {"index.json", "42.jpg", "43.pdf"}
    assert {d["file"] for d in index(tmp_path).values()} == {"42.jpg", "43.pdf"}


def test_an_interrupted_sync_touches_the_ledger_for_a_file_it_restored(
    setup, tmp_path, monkeypatch
):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    (tmp_path / "cache" / "42.pdf").unlink()
    os.utime(ledger, (0, 0))
    stop_at(monkeypatch, 43)
    with pytest.raises(KeyboardInterrupt):
        main(["sync", str(ledger)])
    assert (tmp_path / "cache" / "42.pdf").exists()
    assert ledger.stat().st_mtime > 0


@pytest.mark.parametrize("name", ["42.pdf", "index.json"])
def test_sync_touches_the_ledger_for_a_run_killed_before_it_could(
    setup, tmp_path, name
):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    touched = ledger.stat().st_mtime
    # Killed once the last file was written: all is in place, and newer.
    os.utime(tmp_path / "cache" / name, (LATER, LATER))
    os.utime(ledger, (touched - 60, touched - 60))
    assert main(["sync", str(ledger)]) == 0
    assert ledger.stat().st_mtime >= touched


def refused(*args, **kwargs):
    raise PermissionError(13, "Permission denied")


def test_sync_names_what_failed_when_it_cannot_touch_the_ledger(
    setup, paperless, tmp_path, monkeypatch, capsys
):
    ledger = setup()
    paperless.forbidden.add(43)
    monkeypatch.setattr(os, "utime", refused)
    assert main(["sync", str(ledger)]) == 2
    out, err = capsys.readouterr()
    assert "FAIL Paperless 43:" in err
    assert "1 fetched" in out and "1 failed" in out
    assert f"cannot touch {ledger}: Permission denied" in err
    assert set(index(tmp_path)) == {"42"}


def test_sync_names_what_failed_when_it_cannot_remove_a_file(
    setup, paperless, write_ledger, monkeypatch, capsys
):
    # As Windows refuses to while the file is open.
    assert main(["sync", str(setup())]) == 0
    cited = BODY.replace('paperless-uncited" 43', 'paperless-uncited" 44')
    ledger = write_ledger(cited, {"url": paperless.url, "cache": "cache"})
    monkeypatch.setattr(Path, "unlink", refused)
    capsys.readouterr()
    assert main(["sync", str(ledger)]) == 2
    err = capsys.readouterr().err
    assert "FAIL Paperless 44: no such document" in err
    assert "Permission denied" in err


def test_a_ledger_that_cannot_be_touched_for_a_killed_run_is_no_failure(
    setup, monkeypatch
):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    os.utime(ledger, (0, 0))

    monkeypatch.setattr(os, "utime", refused)
    assert main(["sync", str(ledger)]) == 0


def test_sync_clears_the_half_written_files_of_a_killed_run(
    setup, tmp_path, monkeypatch
):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    cache = tmp_path / "cache"
    ours = {p.name for p in cache.iterdir()}

    def killed(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as m:  # a kill: nothing after it clears up
        m.setattr(os, "replace", killed)
        m.setattr(Path, "unlink", lambda *args, **kwargs: None)
        for write in (
            lambda: cache_.write(cache, "42.pdf", b"%PDF-half"),
            lambda: cache_.write(cache, "index.json", b"{"),
            lambda: cli._link(cache, "42.pdf", tmp_path / "originals" / "42.pdf"),
        ):
            with pytest.raises(KeyboardInterrupt):
                write()
    left = {p.name for p in cache.iterdir()} - ours
    assert len(left) == 3

    theirs = {".42.pdf.tmp", ".notes.abcdefgh.tmp", ".42.pdf.abcdefgh.tmp.bak"}
    for name in theirs:
        (cache / name).write_text("someone else's")
    (cache / ".43.pdf.abcdefgh.tmp").mkdir()
    theirs.add(".43.pdf.abcdefgh.tmp")

    # Another run may be writing them now.
    assert main(["sync", str(ledger)]) == 0
    assert {p.name for p in cache.iterdir()} == ours | theirs | left

    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 2 * 60 * 60)
    assert main(["sync", str(ledger)]) == 0
    assert {p.name for p in cache.iterdir()} == ours | theirs


def test_sync_refuses_a_download_that_does_not_match(
    setup, paperless, tmp_path, capsys
):
    paperless.documents[42]["versions"][0]["checksum"] = "f" * 64
    assert main(["sync", str(setup())]) == 1
    assert not (tmp_path / "cache" / "42.pdf").exists()
    assert "does not match" in capsys.readouterr().err


@pytest.mark.parametrize(
    "arrange, expected",
    [
        (lambda p: p.documents.pop(43), "Paperless 43: no such document"),
        (
            lambda p: p.forbidden.add(43),
            "Paperless 43: exists, but this token may not see it",
        ),
        (
            lambda p: (
                p.documents.pop(43),
                p.failing.add("/api/documents/43/metadata/"),
            ),
            "Paperless 43: not found, and asking Paperless why failed: HTTP 500",
        ),
    ],
    ids=["deleted", "forbidden", "asking why fails"],
)
def test_sync_says_why_a_document_is_unavailable(
    setup, paperless, tmp_path, capsys, arrange, expected
):
    arrange(paperless)
    assert main(["sync", str(setup())]) == 1
    assert expected in capsys.readouterr().err
    assert (tmp_path / "cache" / "42.pdf").exists()


def test_a_cited_id_merged_into_another_document_is_named(setup, paperless, capsys):
    paperless.add_version(42, 43, b"%PDF-statement")
    del paperless.documents[43]
    assert main(["sync", str(setup())]) == 1
    assert (
        "Paperless 43: is now a version of Paperless 42; cite that"
        in capsys.readouterr().err
    )


def test_a_file_paperless_has_lost_is_not_called_a_merged_document(
    setup, paperless, capsys
):
    paperless.lost.add(42)
    assert main(["sync", str(setup())]) == 1
    err = capsys.readouterr().err
    assert "Paperless 42: Paperless has the document but not its file" in err
    assert "version" not in err


def test_sync_keeps_its_copy_of_a_document_it_cannot_fetch_now(
    setup, paperless, tmp_path
):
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
    assert main(["sync", str(setup(originals=originals.as_posix()))]) == 0
    link = tmp_path / "cache" / "42.pdf"
    assert link.is_symlink()  # Windows reads a link back with a \\?\ prefix
    assert os.readlink(link).removeprefix("\\\\?\\") == str(originals / "0000042.PDF")
    assert (tmp_path / "cache" / "43.pdf").read_bytes() == b"%PDF-statement"
    assert [r for r in paperless.requests if "/download/" in r] == [
        "/api/documents/43/download/?original=true"
    ]


@pytest.mark.parametrize("absolute", [False, True])
def test_sync_links_only_to_files_inside_originals(
    setup, paperless, tmp_path, capsys, absolute
):
    originals = tmp_path / "originals"
    originals.mkdir()
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF-receipt")  # the right bytes: only where it is is wrong
    (originals / "0000043.pdf").write_bytes(b"%PDF-statement")
    paperless.documents[42]["versions"][0]["media"] = (
        str(outside) if absolute else "../outside.pdf"
    )
    assert main(["sync", str(setup(originals=originals.as_posix()))]) == 1
    assert (
        "Paperless 42: Paperless names a file outside 'originals'"
        in capsys.readouterr().err
    )
    assert not (tmp_path / "cache" / "42.pdf").exists()


def test_a_link_windows_reads_back_prefixed_is_unchanged(
    setup, paperless, tmp_path, monkeypatch, capsys
):
    originals = tmp_path / "originals"
    originals.mkdir()
    (originals / "0000042.PDF").write_bytes(b"%PDF-receipt")
    (originals / "0000043.pdf").write_bytes(b"%PDF-statement")
    ledger = setup(originals=originals.as_posix())
    assert main(["sync", str(ledger)]) == 0
    readlink = os.readlink
    monkeypatch.setattr(
        os, "readlink", lambda path: "\\\\?\\" + readlink(path).removeprefix("\\\\?\\")
    )
    os.utime(ledger, (LATER, LATER))
    capsys.readouterr()
    assert main(["sync", str(ledger)]) == 0
    assert "2 unchanged" in capsys.readouterr().out
    assert ledger.stat().st_mtime == LATER


@pytest.mark.skipif(sys.platform != "win32", reason="UNC paths are Windows'")
def test_a_link_to_originals_on_a_network_share_is_unchanged(
    setup, paperless, tmp_path, capsys
):
    # This machine's own administrative share stands in for a server's.
    drive, rest = os.path.splitdrive(tmp_path)
    share = Path(f"//localhost/{drive[0]}$" + rest.replace("\\", "/"))
    if not share.is_dir():
        pytest.skip(f"{share} cannot be reached")
    originals = share / "originals"
    originals.mkdir()
    (originals / "0000042.PDF").write_bytes(b"%PDF-receipt")
    (originals / "0000043.pdf").write_bytes(b"%PDF-statement")
    ledger = setup(originals=originals.as_posix())
    assert main(["sync", str(ledger)]) == 0
    assert "2 linked" in capsys.readouterr().out
    os.utime(ledger, (LATER, LATER))
    assert main(["sync", str(ledger)]) == 0
    assert "2 unchanged" in capsys.readouterr().out
    assert ledger.stat().st_mtime == LATER


def test_sync_replaces_a_file_whose_extension_changed(setup, paperless, tmp_path):
    ledger = setup()
    assert main(["sync", str(ledger)]) == 0
    paperless.documents[42]["versions"][0].update(
        original=b"\xff\xd8photo", filename="photo.jpg"
    )
    assert main(["sync", str(ledger)]) == 0
    assert (tmp_path / "cache" / "42.jpg").exists()
    assert not (tmp_path / "cache" / "42.pdf").exists()


def test_a_filename_ending_in_a_newline_gives_no_extension(setup, paperless, tmp_path):
    paperless.documents[42]["versions"][0]["filename"] = "receipt.pdf\n"
    assert main(["sync", str(setup())]) == 0
    names = [p.name for p in (tmp_path / "cache").iterdir()]
    assert "42.pdf" in names
    assert not [name for name in names if "\n" in name]


def test_sync_takes_the_archive_when_asked(setup, paperless, tmp_path):
    paperless.add(42, b"\xff\xd8photo", filename="photo.jpg", archive=b"%PDF-archive")
    assert main(["sync", str(setup(version="archive"))]) == 0
    assert (tmp_path / "cache" / "42.pdf").read_bytes() == b"%PDF-archive"


def test_md5_checksums_from_paperless_2(setup, paperless, tmp_path):
    paperless.v2 = True
    assert main(["sync", str(setup())]) == 0
    assert index(tmp_path)["42"]["checksum"] == hashlib.md5(b"%PDF-receipt").hexdigest()


def test_md5_where_it_is_refused_for_security(setup, paperless, monkeypatch):
    new = hashlib.new

    def fips(name, *args, usedforsecurity=True, **kwargs):  # as a FIPS build of Python
        if name == "md5" and usedforsecurity:
            raise ValueError("[digital envelope routines] unsupported")
        return new(name, *args, usedforsecurity=usedforsecurity, **kwargs)

    monkeypatch.setattr(hashlib, "new", fips)
    paperless.v2 = True
    assert main(["sync", str(setup())]) == 0


# Refusing to run


@pytest.fixture
def encrypted(setup, tmp_path, monkeypatch):
    """An encrypted ledger, run from a folder that is not its own. Beancount
    decrypts one and loads the text, so no plugin learns where it is."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    def make(**config):
        plain = setup(**config)
        text = plain.read_text(encoding="utf-8")
        plain.unlink()
        ledger = tmp_path / "books.beancount.gpg"
        ledger.write_bytes(b"encrypted")
        monkeypatch.setattr(encryption, "read_encrypted_file", lambda name: text)
        return ledger

    monkeypatch.setattr(
        encryption, "is_encrypted_file", lambda name: str(name).endswith(".gpg")
    )
    return make


@pytest.mark.parametrize("command", ["sync", "lock", "check"])
def test_an_encrypted_ledger_with_a_relative_path_is_refused(
    encrypted, tmp_path, capsys, command
):
    before = {"books.beancount.gpg", "elsewhere"}
    ledger = encrypted(lock="paperless.lock")
    assert main([command, str(ledger)]) == 2
    err = capsys.readouterr().err
    assert "'cache' must be a full path" in err and "encrypted" in err
    assert {p.name for p in tmp_path.iterdir()} == before
    assert not list((tmp_path / "elsewhere").iterdir())


def test_an_encrypted_ledger_with_full_paths_works(encrypted, tmp_path):
    ledger = encrypted(
        cache=(tmp_path / "cache").as_posix(),
        lock=(tmp_path / "paperless.lock").as_posix(),
    )
    for command in ("sync", "lock", "check"):
        assert main([command, str(ledger)]) == 0
    assert set(index(tmp_path)) == {"42", "43"}
    assert len(lock_rows(tmp_path)) == 2
    assert not list((tmp_path / "elsewhere").iterdir())


def test_a_ledger_that_does_not_load_cleanly_is_refused(setup, tmp_path, capsys):
    ledger = setup(BODY + 'include "missing.beancount"\n', lock="paperless.lock")
    (tmp_path / "paperless.lock").write_text("# kept\n")
    assert main(["lock", str(ledger)]) == 2
    assert "fix those first" in capsys.readouterr().err
    assert (tmp_path / "paperless.lock").read_text() == "# kept\n"


def test_a_ledger_that_does_not_book_is_refused(setup, tmp_path, capsys):
    ledger = setup(lock="paperless.lock")
    assert main(["sync", str(ledger)]) == 0
    assert main(["lock", str(ledger)]) == 0
    locked = (tmp_path / "paperless.lock").read_text()
    # Two postings with no amount: Beancount drops the entry, and its citation
    ledger.write_text(ledger.read_text().replace("        64.98 USD", ""))
    assert main(["lock", str(ledger)]) == 2
    assert main(["sync", str(ledger)]) == 2
    assert "fix those first" in capsys.readouterr().err
    assert (tmp_path / "paperless.lock").read_text() == locked
    assert (tmp_path / "cache" / "42.pdf").exists()


@pytest.mark.parametrize(
    "typo",
    [
        ("64.98 USD", "64.9.8 USD"),
        ("2026-03-07", "2026-02-30"),
        ("  paperless: 42\n", "  paperless: 42\n  ref: 4a2\n"),
    ],
    ids=["amount", "date", "metadata"],
)
def test_a_typo_the_lexer_rejects_is_refused(setup, tmp_path, capsys, typo):
    ledger = setup(lock="paperless.lock")
    assert main(["sync", str(ledger)]) == 0
    assert main(["lock", str(ledger)]) == 0
    locked = (tmp_path / "paperless.lock").read_text()
    # Beancount drops the whole entry, and its citation, with a lexer error
    ledger.write_text(ledger.read_text().replace(*typo))
    assert main(["lock", str(ledger)]) == 2
    assert main(["sync", str(ledger)]) == 2
    assert "fix those first" in capsys.readouterr().err
    assert (tmp_path / "paperless.lock").read_text() == locked
    assert (tmp_path / "cache" / "42.pdf").exists()


def test_a_plugin_that_cannot_be_imported_is_named(
    setup, paperless, write_ledger, capsys
):
    config = {"url": paperless.url, "cache": "cache"}
    ledger = write_ledger(BODY, config, "no_such_plugin")
    assert main(["sync", str(ledger)]) == 2
    err = capsys.readouterr().err
    assert "the plugin no_such_plugin cannot be imported here" in err
    assert "Traceback" not in err


def test_a_failed_balance_assertion_leaves_the_citations_whole(setup, tmp_path):
    ledger = setup(BODY + "2026-03-14 balance Liabilities:Card 0.00 USD\n")
    assert main(["sync", str(ledger)]) == 0
    assert (tmp_path / "cache" / "42.pdf").exists()


def test_each_harmless_error_names_a_type_there_is():
    for name in cli.HARMLESS:
        module, _, kind = name.rpartition(".")
        if module.startswith("fava.") and importlib.util.find_spec("fava") is None:
            continue
        assert isinstance(getattr(importlib.import_module(module), kind), type), name


def test_a_wrong_citation_is_refused(setup, capsys):
    assert (
        main(["check", str(setup(BODY.replace("paperless: 42", 'paperless: "42"')))])
        == 2
    )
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
    ledger.write_text(
        ledger.read_text().replace(paperless.url, paperless.url + "/nothing")
    )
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


def test_a_token_file_an_editor_saved_with_a_byte_order_mark_is_read(
    setup, monkeypatch, tmp_path
):
    monkeypatch.setenv("BEANCOUNT_PAPERLESS_TOKEN", "")
    (tmp_path / "token").write_bytes("\ufefftest-token\r\n".encode())
    assert main(["sync", str(setup(token_file="token"))]) == 0


def test_a_token_file_that_is_not_text_is_said_plainly(
    setup, monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("BEANCOUNT_PAPERLESS_TOKEN", "")
    (tmp_path / "token").write_bytes(b"\xfftest-token")
    assert main(["sync", str(setup(token_file="token"))]) == 2
    assert "is not UTF-8 text" in capsys.readouterr().err


def test_a_redirect_is_named_and_not_followed(setup, paperless, capsys):
    seen = []

    class Elsewhere(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append(self.path)
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server, url = serve(Elsewhere)
    try:
        paperless.redirect = f"{url}/api/documents/1/"
        assert main(["check", str(setup())]) == 2
    finally:
        server.shutdown()
        server.server_close()
    assert seen == []
    err = capsys.readouterr().err
    assert f"Paperless redirects to '{url}/api/documents/1/'" in err
    assert "token" not in err


@pytest.mark.parametrize(
    "command, arrange, expected",
    [
        ("sync", lambda tmp: (tmp / "cache").write_text("a file"), "is not a folder"),
        ("check", lambda tmp: (tmp / "paperless.lock").mkdir(), "cannot read"),
        (
            "check",
            lambda tmp: (tmp / "paperless.lock").write_bytes(b"\xff\xfe"),
            "is not UTF-8 text",
        ),
    ],
)
def test_a_misplaced_file_is_said_plainly(
    setup, tmp_path, capsys, command, arrange, expected
):
    arrange(tmp_path)
    assert main([command, str(setup(lock="paperless.lock"))]) == 2
    err = capsys.readouterr().err
    assert expected in err and "Traceback" not in err


def test_an_unexpected_error_is_named_not_a_traceback(setup, monkeypatch, capsys):
    def broken(*args):
        raise RuntimeError("something odd")

    monkeypatch.setattr(cli, "sync", broken)
    assert main(["sync", str(setup())]) == 2
    assert "beancount-paperless: RuntimeError: something odd" in capsys.readouterr().err


def test_a_malformed_answer_fails_that_document_only(
    setup, paperless, monkeypatch, capsys
):
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    document = Paperless.document

    def odd(self, doc):
        answer = document(self, doc)
        if doc == 42:
            answer["versions"] = ["not a version"]
        return answer

    monkeypatch.setattr(Paperless, "document", odd)
    assert main(["check", str(ledger)]) == 1
    err = capsys.readouterr().err
    assert "Paperless 42: unexpected answer" in err and "Paperless 43" not in err


def test_a_malformed_root_answer_still_names_the_merge(
    setup, paperless, monkeypatch, capsys
):
    paperless.add_version(42, 43, b"%PDF-statement")
    del paperless.documents[43]
    answer = Paperless._json
    monkeypatch.setattr(
        Paperless,
        "_json",
        lambda self, path: {} if path.endswith("/root/") else answer(self, path),
    )
    assert main(["sync", str(setup())]) == 1
    assert (
        "Paperless 43: is now a version of another document" in capsys.readouterr().err
    )


# lock and check


def test_lock_then_check(setup, paperless, tmp_path, capsys):
    ledger = setup(lock="paperless.lock")
    assert main(["check", str(ledger)]) == 1
    assert "cited but not locked" in capsys.readouterr().err

    assert main(["lock", str(ledger)]) == 0
    assert lock_rows(tmp_path) == [
        f"42\t42\tsha256:{sha(b'%PDF-receipt')}\tReceipt",
        f"43\t43\tsha256:{sha(b'%PDF-statement')}\tStatement",
    ]
    assert main(["check", str(ledger)]) == 0


def test_check_tells_a_new_version_from_a_changed_or_deleted_one(
    setup, paperless, tmp_path, capsys
):
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0

    paperless.add_version(42, 1042, b"%PDF-rotated")
    assert main(["check", str(ledger)]) == 1
    assert (
        "Paperless 42: has a newer version than the one cited"
        in capsys.readouterr().err
    )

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


def test_a_lock_made_on_paperless_2_survives_the_upgrade(
    setup, paperless, tmp_path, capsys
):
    paperless.v2 = True
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    assert lock_rows(tmp_path)[0] == (
        f"42\t\tmd5:{hashlib.md5(b'%PDF-receipt').hexdigest()}\tReceipt"
    )
    assert main(["check", str(ledger)]) == 0

    paperless.v2 = False  # Paperless 3: SHA-256, and versions
    assert main(["check", str(ledger)]) == 0
    paperless.documents[43]["versions"][0]["original"] = b"%PDF-replaced"
    assert main(["check", str(ledger)]) == 1
    assert "Paperless 43: holds a different file" in capsys.readouterr().err


def test_a_lock_made_on_paperless_2_names_a_newer_version(setup, paperless, capsys):
    paperless.v2 = True
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    paperless.v2 = False
    paperless.add_version(42, 1042, b"%PDF-rotated")
    assert main(["check", str(ledger)]) == 1
    assert (
        "Paperless 42: has a newer version than the one cited"
        in capsys.readouterr().err
    )


def test_a_lock_row_with_no_title_survives_an_editor(setup, paperless, tmp_path):
    paperless.documents[42]["title"] = ""
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    lock = tmp_path / "paperless.lock"
    lock.write_text(
        "".join(line.rstrip() + "\n" for line in lock.read_text().splitlines())
    )
    assert main(["check", str(ledger)]) == 0


def test_a_lock_an_editor_saved_with_a_byte_order_mark_is_read(setup, tmp_path):
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    lock = tmp_path / "paperless.lock"
    lock.write_bytes("\ufeff".encode() + lock.read_bytes())
    assert main(["check", str(ledger)]) == 0


def test_a_lock_naming_an_id_twice_is_refused(setup, tmp_path, capsys):
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    lock = tmp_path / "paperless.lock"
    lock.write_text(lock.read_text() + lock_rows(tmp_path)[0] + "\n")
    assert main(["check", str(ledger)]) == 2
    assert "paperless.lock:6: a second row for Paperless 42" in capsys.readouterr().err


@pytest.mark.parametrize("there", [True, False], ids=["there", "not yet"])
def test_lock_writes_the_file_a_link_names(setup, paperless, tmp_path, there):
    (tmp_path / "locks").mkdir()
    real = tmp_path / "locks" / "real.lock"
    link = tmp_path / "paperless.lock"
    ledger = setup(lock="paperless.lock")
    if there:
        assert main(["lock", str(ledger)]) == 0
        link.rename(real)
        paperless.add_version(42, 50, b"%PDF-rotated")
    link.symlink_to(Path("locks") / "real.lock")
    assert main(["lock", "--accept", "42", str(ledger)]) == 0
    assert link.is_symlink()
    assert real.read_text(encoding="utf-8") == link.read_text(encoding="utf-8")
    assert len(lock_rows(tmp_path)) == 2
    assert main(["check", str(ledger)]) == 0


def test_lock_names_what_failed_when_it_cannot_write_its_file(
    setup, paperless, tmp_path, monkeypatch, capsys
):
    ledger = setup(lock="paperless.lock")
    paperless.forbidden.add(43)
    monkeypatch.setattr(cache_, "write", refused)
    assert main(["lock", str(ledger)]) == 2
    out, err = capsys.readouterr()
    assert "FAIL Paperless 43:" in err
    assert f"cannot write {tmp_path / 'paperless.lock'}: Permission denied" in err
    assert "newly recorded" not in out


def test_lock_makes_no_folder_at_the_end_of_a_link(setup, tmp_path, capsys):
    # A drive that is not mounted, say: its lock is there, not gone.
    link = tmp_path / "paperless.lock"
    link.symlink_to(tmp_path / "away" / "real.lock")
    assert main(["lock", str(setup(lock="paperless.lock"))]) == 2
    assert "No such file or directory" in capsys.readouterr().err
    assert link.is_symlink()
    assert not (tmp_path / "away").exists()


def test_lock_refuses_to_accept_what_the_ledger_does_not_cite(
    setup, paperless, tmp_path, capsys
):
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    before = (tmp_path / "paperless.lock").read_bytes()
    paperless.add_version(42, 50, b"%PDF-rotated")
    capsys.readouterr()

    wrong = ["--accept", "42", "--accept", "24", "--accept", "7"]
    assert main(["lock", *wrong, str(ledger)]) == 2
    out, err = capsys.readouterr()
    assert "Paperless 7, 24;" in err and "42" not in err and not out
    assert (tmp_path / "paperless.lock").read_bytes() == before

    # A registered document is accepted as a cited one is.
    both = ["--accept", "42", "--accept", "43"]
    assert main(["lock", *both, str(ledger)]) == 0
    assert "2 newly recorded" in capsys.readouterr().out
    assert main(["check", str(ledger)]) == 0


def test_lock_accept_keeps_the_row_when_it_cannot_fetch(setup, paperless, tmp_path):
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    before = lock_rows(tmp_path)
    paperless.forbidden.add(42)
    assert main(["lock", "--accept", "42", str(ledger)]) == 1
    assert lock_rows(tmp_path) == before


@pytest.mark.parametrize(
    "version, checksum",
    [
        ("1042x", None),
        (True, None),
        (1042, "z" * 64),
        (1042, "e" * 63 + "\t"),
    ],
    ids=["version not a number", "version true", "checksum not hex", "checksum tab"],
)
def test_lock_records_only_what_it_can_read_back(
    setup, paperless, tmp_path, capsys, version, checksum
):
    ledger = setup(lock="paperless.lock")
    assert main(["lock", str(ledger)]) == 0
    before = lock_rows(tmp_path)
    paperless.add_version(42, version, b"%PDF-rotated")
    newest = paperless.documents[42]["versions"][0]
    newest["media"] = False  # the fake names a stored file by a numeric ID
    if checksum:
        newest["checksum"] = checksum
    capsys.readouterr()
    assert main(["lock", "--accept", "42", str(ledger)]) == 1
    assert "FAIL Paperless 42: unrecognised" in capsys.readouterr().err
    assert lock_rows(tmp_path) == before
    assert main(["check", str(ledger)]) == 1  # the newer version, not the lock


@pytest.mark.parametrize(
    "row",
    [
        f"+42\t42\tsha256:{'e' * 64}",
        f"42\t-3\tsha256:{'e' * 64}",
        f"42\t0\tsha256:{'e' * 64}",
        f"42\t42\tsha256:{'z' * 64}",
        f"42\t42\tsha256:{'E' * 64}",
        f"42\t42\tmd5:{'e' * 64}",
    ],
    ids=["id signed", "version negative", "version zero", "not hex", "upper", "md5 64"],
)
def test_a_lock_row_is_read_whole_or_refused(setup, tmp_path, capsys, row):
    ledger = setup(lock="paperless.lock")
    (tmp_path / "paperless.lock").write_text(f"# header\n{row}\n")
    assert main(["check", str(ledger)]) == 2
    assert "paperless.lock:2: not a lock row" in capsys.readouterr().err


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


@pytest.mark.parametrize("v2", [False, True], ids=["paperless 3", "paperless 2"])
@pytest.mark.parametrize("lock", [None, "paperless.lock"], ids=["no lock", "locked"])
def test_check_names_a_document_whose_file_paperless_has_lost(
    setup, paperless, capsys, lock, v2
):
    paperless.v2 = v2
    ledger = setup(**({"lock": lock} if lock else {}))
    if lock:
        assert main(["lock", str(ledger)]) == 0
    assert main(["check", str(ledger)]) == 0
    paperless.lost.add(42)
    paperless.requests.clear()
    capsys.readouterr()
    assert main(["check", str(ledger)]) == 1
    out, err = capsys.readouterr()
    assert err == "FAIL Paperless 42: Paperless has the document but not its file\n"
    assert "1 failed" in out
    assert not [r for r in paperless.requests if "/download/" in r]


def test_check_does_not_call_a_file_lost_that_paperless_gives_no_word_of(
    setup, paperless, monkeypatch
):
    metadata = Paperless.metadata

    def silent(self, doc, version=None):
        answer = metadata(self, doc, version)
        del answer["original_size"]
        return answer

    monkeypatch.setattr(Paperless, "metadata", silent)
    assert main(["check", str(setup())]) == 0
