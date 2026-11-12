"""A fake Paperless and invented ledgers. Nothing here is anyone's real data."""

from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

TOKEN = "test-token"


class FakePaperless:
    """Serves the few endpoints the tool uses, from documents held in memory."""

    def __init__(self):
        self.documents: dict[int, dict] = {}
        self.requests: list[str] = []
        self.algorithm = hashlib.sha256

    def add(self, doc: int, body: bytes, title: str = "Receipt",
            created: str = "2026-03-07", filename: str = "receipt.pdf",
            archive: bytes | None = None) -> None:
        self.documents[doc] = {"title": title, "created": created,
                               "filename": filename, "original": body,
                               "archive": archive, "checksum": None}

    def checksum(self, doc: int) -> str:
        d = self.documents[doc]
        return d["checksum"] or self.algorithm(d["original"]).hexdigest()

    def metadata(self, doc: int) -> dict:
        d = self.documents[doc]
        archive = d["archive"]
        return {"original_checksum": self.checksum(doc),
                "original_filename": d["filename"],
                "media_filename": f"{doc:07d}{Path(d['filename']).suffix}",
                "has_archive_version": archive is not None,
                "archive_checksum": self.algorithm(archive).hexdigest() if archive else None}


def _handler(fake: FakePaperless):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, kind: str = "application/json"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            fake.requests.append(self.path)
            if self.headers.get("Authorization") != f"Token {TOKEN}":
                return self._send(401, b'{"detail": "Invalid token."}')
            url = urlparse(self.path)
            parts = [p for p in url.path.split("/") if p]
            if len(parts) < 3 or parts[:2] != ["api", "documents"] or not parts[2].isdigit():
                return self._send(404, b"{}")
            doc = int(parts[2])
            if doc not in fake.documents:
                return self._send(404, b'{"detail": "No Document matches the given query."}')
            d = fake.documents[doc]
            rest = parts[3:]
            if not rest:
                body = {"id": doc, "title": d["title"], "created": d["created"]}
                return self._send(200, json.dumps(body).encode())
            if rest == ["metadata"]:
                return self._send(200, json.dumps(fake.metadata(doc)).encode())
            if rest == ["download"]:
                original = parse_qs(url.query).get("original") == ["true"]
                body = d["original"] if original or d["archive"] is None else d["archive"]
                return self._send(200, body, "application/octet-stream")
            return self._send(404, b"{}")

    return Handler


@pytest.fixture
def paperless():
    fake = FakePaperless()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(fake))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fake.url = f"http://127.0.0.1:{server.server_address[1]}"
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

    def write(body: str, config: dict | None) -> Path:
        line = "" if config is None else f'plugin "beancount_paperless" "{config!r}"\n'
        path = tmp_path / "books.beancount"
        path.write_text(line + HEADER + body, encoding="utf-8")
        return path

    return write
