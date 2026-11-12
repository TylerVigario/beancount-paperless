"""The cache `sync` fills and the plugin reads.

    <cache>/index.json   what each cited document is, and its file
    <cache>/42.pdf       the document, under its ID and its own extension

It holds only documents the ledger cites, and nothing in it is a record: it
can be deleted and filled again at any time. A file is named by ID because
Paperless renames documents whenever their fields change, and the ledger
never holds a path.

The folder is the cache's alone. `sync` refuses one that holds anything but
a cache, and removes only files its own index named, so pointing `cache` at
the wrong folder cannot cost a file.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

INDEX = "index.json"
FILE = re.compile(r"^[1-9][0-9]*\.[A-Za-z0-9]{1,10}$")
EXTENSION = re.compile(r"^\.[A-Za-z0-9]{1,10}$")


def _valid(doc: object, document: object) -> bool:
    return (isinstance(doc, str) and doc.isdigit() and isinstance(document, dict)
            and isinstance(document.get("file"), str)
            and FILE.match(document["file"]) is not None
            and document["file"].split(".")[0] == doc)


def load(cache: Path) -> dict[str, dict] | None:
    """The cached documents by ID, or None if the cache has no readable index.

    An entry that does not name a file of its own, `<ID>.<ext>` in the cache
    folder, is dropped, so an index edited by hand can point nowhere else."""
    try:
        index = json.loads((cache / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    documents = index.get("documents") if isinstance(index, dict) else None
    if not isinstance(documents, dict):
        return None
    return {doc: document for doc, document in documents.items()
            if _valid(doc, document)}


def save(cache: Path, documents: dict[str, dict]) -> bool:
    """Write the index; whether it changed."""
    text = json.dumps({"documents": dict(sorted(documents.items(),
                                                key=lambda kv: int(kv[0])))},
                      indent=1) + "\n"
    path = cache / INDEX
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except OSError:
        pass
    cache.mkdir(parents=True, exist_ok=True)
    tmp = cache / f".{INDEX}.tmp"
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return True


def path(cache: Path, document: dict) -> Path:
    """Where a cached document's file is: absolute, but not resolved, since a
    file may be a link to Paperless's own and its name is what Fava matches."""
    return Path(os.path.abspath(cache / document["file"]))


def foreign(cache: Path) -> list[str]:
    """What is in the folder that a cache would not hold, if it has no index."""
    if not cache.is_dir() or (cache / INDEX).exists():
        return []
    return sorted(p.name for p in cache.iterdir() if not p.name.startswith("."))
