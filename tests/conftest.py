"""A fake Paperless and invented ledgers. Nothing here is anyone's real data.

The fake follows Paperless 3.4 where the tool depends on it: a document has
versions, newest first, each its own ID with the root's ID the oldest; a
version's own ID answers on /metadata/, /download/ and /root/ but not on the
document's own page; a document the token may not see is a 404 on its page
and a 403 elsewhere; a document whose file is gone from disk is a 404 on its
download, and its metadata gives the file no size. With `v2 = True` it is Paperless 2 instead: no versions, and MD5
checksums.
"""

from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

TOKEN = "test-token"


def pytest_report_header():
    """Name the Beancount and Fava a run tested, since CI's bounds resolve them."""
    found = []
    for name in ("beancount", "fava"):
        try:
            found.append(f"{name} {version(name)}")
        except PackageNotFoundError:
            found.append(f"{name} absent")
    return ", ".join(found)


class FakePaperless:
    def __init__(self):
        self.documents: dict[int, dict] = {}
        self.forbidden: set[int] = set()
        self.lost: set[int] = set()
        self.requests: list[str] = []
        self.headers: list[dict] = []
        self.v2 = False
        self.redirect: str | None = None  # where every request is redirected
        self.failing: set[str] = set()  # paths answered with a server error

    def add(
        self,
        doc: int,
        body: bytes,
        title: str = "Receipt",
        created: str = "2026-03-07",
        filename: str = "receipt.pdf",
        archive: bytes | None = None,
    ) -> None:
        self.documents[doc] = {
            "title": title,
            "created": created,
            "versions": [
                {
                    "id": doc,
                    "original": body,
                    "archive": archive,
                    "filename": filename,
                    "checksum": None,
                    "media": True,
                }
            ],
        }

    def add_version(self, doc: int, vid: int, body: bytes) -> None:
        self.documents[doc]["versions"].insert(
            0,
            {
                "id": vid,
                "original": body,
                "archive": None,
                "checksum": None,
                "filename": self.documents[doc]["versions"][0]["filename"],
                "media": True,
            },
        )

    def checksum(self, body: bytes) -> str:
        return (hashlib.md5 if self.v2 else hashlib.sha256)(body).hexdigest()

    def version(self, vid: int) -> tuple[int, dict] | None:
        for doc, d in self.documents.items():
            for v in d["versions"]:
                if v["id"] == vid:
                    return doc, v
        return None

    def metadata(self, v: dict, lost: bool = False) -> dict:
        archive = v["archive"]
        media = v["media"]  # True for the usual name, False for none, or a name
        return {
            "original_checksum": v["checksum"] or self.checksum(v["original"]),
            "original_size": None if lost else len(v["original"]),
            "original_filename": v["filename"],
            "original_mime_type": "application/pdf",
            "media_filename": media
            if isinstance(media, str)
            else f"{v['id']:07d}{Path(v['filename']).suffix}"
            if media
            else None,
            "has_archive_version": archive is not None,
            "archive_checksum": self.checksum(archive) if archive else None,
        }


def _handler(fake: FakePaperless):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes = b"{}", kind: str = "application/json"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, value) -> None:
            self._send(200, json.dumps(value).encode())

        def do_GET(self):
            fake.requests.append(self.path)
            fake.headers.append(dict(self.headers))
            if fake.redirect:
                self.send_response(302)
                self.send_header("Location", fake.redirect)
                self.end_headers()
                return
            if self.headers.get("Authorization") != f"Token {TOKEN}":
                return self._send(401, b'{"detail": "Invalid token."}')
            url = urlparse(self.path)
            if url.path in fake.failing:
                return self._send(500, b"Server Error", "text/plain")
            query = parse_qs(url.query)
            parts = [p for p in url.path.split("/") if p]
            if parts == ["api", "documents"]:
                return self._json({"count": len(fake.documents), "results": []})
            if (
                len(parts) < 3
                or parts[:2] != ["api", "documents"]
                or not parts[2].isdigit()
            ):
                return self._send(404)
            pk, rest = int(parts[2]), parts[3:]
            found = fake.version(pk)
            if found is None:
                return self._send(404)
            doc, v = found
            d = fake.documents[doc]
            if not rest:
                if (
                    pk != doc or doc in fake.forbidden
                ):  # roots only, and only visible ones
                    return self._send(404)
                body = {"id": doc, "title": d["title"], "created": d["created"]}
                if not fake.v2:
                    body["versions"] = [
                        {
                            "id": x["id"],
                            "checksum": fake.metadata(x)["original_checksum"],
                            "is_root": x["id"] == doc,
                        }
                        for x in d["versions"]
                    ]
                return self._json(body)
            if doc in fake.forbidden:
                return self._send(403, b"Insufficient permissions")
            if pk == doc and query.get("version"):
                found = fake.version(int(query["version"][0]))
                if found is None or found[0] != doc:
                    return self._send(404)
                v = found[1]
            elif pk == doc:
                v = d["versions"][0]
            if rest == ["metadata"]:
                return self._json(fake.metadata(v, lost=doc in fake.lost))
            if rest == ["root"]:
                return self._json({"root_id": doc})
            if rest == ["download"]:
                if doc in fake.lost:
                    return self._send(404)
                original = query.get("original") == ["true"]
                body = (
                    v["original"] if original or v["archive"] is None else v["archive"]
                )
                return self._send(200, body, "application/octet-stream")
            return self._send(404)

    return Handler


def serve(handler) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
def paperless():
    fake = FakePaperless()
    server, fake.url = serve(_handler(fake))
    yield fake
    server.shutdown()
    server.server_close()


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("BEANCOUNT_PAPERLESS_TOKEN", TOKEN)
    return TOKEN


HEADER = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Bank
2026-01-01 open Liabilities:Card
2026-01-01 open Expenses:Materials
2026-01-01 open Expenses:Phone
"""


@pytest.fixture
def write_ledger(tmp_path):
    """Write an invented ledger with the plugin line config, return its path."""

    def write(body: str, config: dict | None, *after: str) -> Path:
        lines = "" if config is None else f'plugin "beancount_paperless" "{config!r}"\n'
        lines += "".join(f'plugin "{name}"\n' for name in after)
        path = tmp_path / "books.beancount"
        path.write_text(lines + HEADER + body, encoding="utf-8")
        return path

    return write
