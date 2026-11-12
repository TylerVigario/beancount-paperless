"""A small Paperless-ngx API client: just what sync, lock and check need.

Standard library only. The token is sent as `Authorization: Token ...` and is
never printed, logged or written anywhere.
"""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.request


class PaperlessError(RuntimeError):
    """Paperless could not be asked, or answered with an error."""


class Missing(PaperlessError):
    """Paperless holds no document with that ID, or not one this token may see."""


def digest(body: bytes, checksum: str) -> str:
    """body's digest in the algorithm Paperless used for checksum.

    Paperless 3 records SHA-256 and earlier versions MD5; comparing against
    the wrong one proves nothing, so the algorithm is read from the length."""
    algorithm = {64: hashlib.sha256, 32: hashlib.md5}.get(len(checksum or ""))
    if algorithm is None:
        raise PaperlessError(f"unrecognised checksum {checksum!r}")
    return algorithm(body).hexdigest()


class Paperless:
    def __init__(self, url: str, token: str, timeout: float = 60):
        self.api = url.rstrip("/") + "/api"
        self._token = token
        self.timeout = timeout

    def _get(self, path: str, accept: str = "application/json") -> bytes:
        request = urllib.request.Request(
            self.api + path,
            headers={"Authorization": f"Token {self._token}", "Accept": accept})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                raise Missing(f"HTTP {exc.code}") from None
            raise PaperlessError(f"HTTP {exc.code} for {path}") from None
        except urllib.error.URLError as exc:
            raise PaperlessError(f"cannot reach Paperless: {exc.reason}") from None

    def _json(self, path: str) -> dict:
        try:
            return json.loads(self._get(path))
        except ValueError:
            raise PaperlessError(f"Paperless did not answer {path} with JSON") from None

    def document(self, doc: int) -> dict:
        """The document's title, created date and the like."""
        return self._json(f"/documents/{doc}/")

    def metadata(self, doc: int) -> dict:
        """Its file names and checksums, original and archived."""
        return self._json(f"/documents/{doc}/metadata/")

    def download(self, doc: int, original: bool) -> bytes:
        """The original as given to Paperless, or its archived PDF."""
        query = "?original=true" if original else ""
        return self._get(f"/documents/{doc}/download/{query}", accept="*/*")
