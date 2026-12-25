"""The cache `sync` fills and the plugin reads.

    <cache>/index.json   what each cited document is, and its file
    <cache>/42.pdf       the document, under its ID and its own extension

It holds only documents the ledger cites, and nothing in it is a record: it
can be deleted and filled again at any time. A file is named by ID because
Paperless renames documents whenever their fields change, and the ledger
never holds a path.

The folder is the cache's alone. `sync` refuses one that already holds files
but no index of a cache, and replaces and removes only files its own index
named and temporary ones of its own, so pointing `cache` at the wrong folder
cannot cost a file.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path

INDEX = "index.json"
# Each matched whole, by fullmatch: `$` also matches before a final newline.
FILE = re.compile(r"[1-9][0-9]*\.[A-Za-z0-9]{1,10}")
EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,10}")
# What a file is called until it is whole, by `write` here and by the command's
# links: a name of the cache's own, hidden, and something random.
TEMPORARY = re.compile(rf"\.(?:{re.escape(INDEX)}|{FILE.pattern})\.[a-z0-9_]+\.tmp")
ABANDONED = 60 * 60  # seconds, far past any one file's writing


def _valid(doc: object, document: object) -> bool:
    return (
        isinstance(doc, str)
        and doc.isdigit()
        and isinstance(document, dict)
        and isinstance(document.get("file"), str)
        and FILE.fullmatch(document["file"]) is not None
        and document["file"].split(".")[0] == doc
    )


def _read(cache: Path) -> dict:
    """The index as it stands, or nothing if there is no readable one."""
    try:
        index = json.loads((cache / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return index if isinstance(index, dict) else {}


def load(cache: Path) -> dict[str, dict] | None:
    """The cached documents by ID, or None if the cache has no readable index.

    An entry that does not name a file of its own, `<ID>.<ext>` in the cache
    folder, is dropped, so an index edited by hand can point nowhere else."""
    documents = _read(cache).get("documents")
    if not isinstance(documents, dict):
        return None
    return {
        doc: document for doc, document in documents.items() if _valid(doc, document)
    }


def save(cache: Path, documents: dict[str, dict]) -> bool:
    """Write the index; whether it changed."""
    text = (
        json.dumps(
            {"documents": dict(sorted(documents.items(), key=lambda kv: int(kv[0])))},
            indent=1,
        )
        + "\n"
    )
    try:
        if (cache / INDEX).read_text(encoding="utf-8") == text:
            return False
    except (OSError, ValueError):
        pass
    cache.mkdir(parents=True, exist_ok=True)
    write(cache, INDEX, text.encode("utf-8"))
    return True


def write(folder: Path, name: str, body: bytes) -> None:
    """Replace folder/name with body, through a file no one else can be
    holding: a fixed temporary name could be a leftover link to anywhere, and
    two runs at once would share it."""
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body)
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)
        os.replace(tmp, folder / name)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def tidy(cache: Path) -> None:
    """Remove the temporary files that killed runs left. One still fresh may be
    another run's, about to take its place."""
    for file in list(cache.iterdir()):
        if TEMPORARY.fullmatch(file.name):
            with contextlib.suppress(OSError):  # gone already, or for the next run
                status = file.lstat()
                if (
                    not stat.S_ISDIR(status.st_mode)
                    and time.time() - status.st_mtime > ABANDONED
                ):
                    file.unlink()


def newer(cache: Path, documents: dict[str, dict], ledger: Path) -> bool:
    """Whether the index or a document's file was put in the cache since the
    ledger was last written. A run touches the ledger last, so one was killed
    before it could."""
    then = ledger.stat().st_mtime_ns
    for name in (INDEX, *(document["file"] for document in documents.values())):
        with contextlib.suppress(OSError):  # a file that is not there is not newer
            if (cache / name).lstat().st_mtime_ns > then:
                return True
    return False


def path(cache: Path, document: dict) -> Path:
    """Where a cached document's file is: absolute, but not resolved, since a
    file may be a link to Paperless's own and its name is what Fava matches."""
    return Path(os.path.abspath(cache / document["file"]))


def foreign(cache: Path) -> list[str]:
    """What is in the folder, if it is not a cache: one with no index of a
    cache's own -- an `index.json` of anything else is someone else's. A
    cache's own holds what `save` writes and nothing more: `documents` alone,
    empty or with a document in it."""
    if not cache.is_dir():
        return []
    index = _read(cache)
    if set(index) == {"documents"} and (index["documents"] == {} or load(cache)):
        return []
    return sorted(p.name for p in cache.iterdir() if not p.name.startswith("."))
