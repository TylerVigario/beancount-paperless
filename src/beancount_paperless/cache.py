"""The cache `sync` fills and the plugin reads.

    <cache>/index.json   what each cited document is, and its file
    <cache>/42.pdf       the document, under its ID and its own extension

It holds only documents the ledger cites, and nothing in it is a record: it
can be deleted and filled again at any time. A file is named by ID because
Paperless renames documents whenever their fields change, and the ledger
never holds a path.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

INDEX = "index.json"
FILE = re.compile(r"^[1-9][0-9]*\.[A-Za-z0-9]+$")


def load(cache: Path) -> dict[str, dict] | None:
    """The cached documents by ID, or None if the cache has no readable index."""
    try:
        index = json.loads((cache / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    documents = index.get("documents") if isinstance(index, dict) else None
    return documents if isinstance(documents, dict) else None


def save(cache: Path, documents: dict[str, dict]) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    tmp = cache / f".{INDEX}.tmp"
    tmp.write_text(json.dumps({"documents": dict(sorted(documents.items(),
                                                          key=lambda kv: int(kv[0])))},
                              indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, cache / INDEX)


def path(cache: Path, document: dict) -> Path:
    """Where a cached document's file is: absolute, but not resolved, since a
    file may be a link to Paperless's own and its name is what Fava matches."""
    return Path(os.path.abspath(cache / document["file"]))


def managed(cache: Path) -> list[Path]:
    """The document files in the cache, which sync may replace or remove."""
    if not cache.is_dir():
        return []
    return sorted(p for p in cache.iterdir() if FILE.match(p.name))
