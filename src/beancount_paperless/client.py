"""A small Paperless-ngx API client: just what sync, lock and check need.

Standard library only, and read-only: every call is a GET. The token is sent
as `Authorization: Token ...` to Paperless's address and nowhere else, and is
never printed, logged or written anywhere. No redirect is followed: one is
named, so that `url` can be set to where it leads.

A proxy the environment names (`https_proxy`, `http_proxy`, `no_proxy`) is
used, as urllib, curl and requests all use one: where traffic goes on its way
is the host's to say. Over https a proxy carries an encrypted tunnel and never
sees the token; over http it can read it, as can anything else on the way.

No API version is requested. Paperless answers with its own default, and the
only field read here that differs between versions is `created`, a date from
version 9 and a datetime before it; callers keep its first ten characters.
Pinning a version would make every server that lacks it answer 406.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import urllib.error
import urllib.request

ALGORITHMS = {64: "sha256", 32: "md5"}
NO_FILE = "Paperless has the document but not its file"


class ApiError(RuntimeError):
    """Paperless could not be asked, or answered with an error."""


class Unauthorized(ApiError):
    """Paperless refused the token."""


class Forbidden(ApiError):
    """The document exists, but this token's user may not see it."""


class Missing(ApiError):
    """Paperless holds no such document."""


def algorithm(checksum: str) -> str:
    """The algorithm a Paperless checksum was made with.

    Paperless 3 records SHA-256 and earlier versions MD5, with no field to say
    which; 3.0 recomputed every stored checksum, except for files missing at
    the time, so one library can hold both. The length tells them apart."""
    name = ALGORITHMS.get(len(checksum or ""))
    if name is None:
        raise ApiError(f"unrecognised checksum {checksum!r}")
    return name


def digest(body: bytes, name: str) -> str:
    # Not for security: Python built for FIPS refuses MD5 unless told so.
    return hashlib.new(name, body, usedforsecurity=False).hexdigest()


class _Refuse(urllib.request.HTTPRedirectHandler):
    """Follow no redirect. Followed, it would carry the token wherever it
    led; with the token held back, the next answer would blame the token."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_Refuse)


class Paperless:
    def __init__(self, url: str, token: str, timeout: float = 60):
        self.api = url.rstrip("/") + "/api"
        self._token = token
        self.timeout = timeout

    def _get(self, path: str, accept: str = "application/json") -> bytes:
        request = urllib.request.Request(self.api + path, headers={"Accept": accept})
        request.add_unredirected_header("Authorization", f"Token {self._token}")
        try:
            with _OPENER.open(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                # As written, since the server wrote it, not the user
                raise ApiError(
                    f"Paperless redirects to {exc.headers.get('Location')!r}; "
                    f"set 'url' to the address it is served at"
                ) from None
            kind = {401: Unauthorized, 403: Forbidden, 404: Missing}.get(
                exc.code, ApiError
            )
            raise kind(f"HTTP {exc.code}") from None
        except urllib.error.URLError as exc:
            raise ApiError(f"cannot reach Paperless: {exc.reason}") from None
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise ApiError(f"the request failed: {type(exc).__name__}") from None

    def _json(self, path: str) -> dict:
        body = self._get(path)
        try:
            answer = json.loads(body)
        except ValueError:
            raise ApiError("Paperless did not answer with JSON") from None
        if not isinstance(answer, dict):
            raise ApiError("Paperless answered with something other than an object")
        return answer

    def probe(self) -> None:
        """One cheap request that proves the address and the token."""
        self._json("/documents/?page_size=1&fields=id")

    def document(self, doc: int) -> dict:
        """Title, created date and, from Paperless 3, its versions, newest
        first. Only these fields: the default answer carries the OCR text."""
        return self._json(f"/documents/{doc}/?fields=id,title,created,versions")

    def metadata(self, doc: int, version: int | None = None) -> dict:
        """File names and checksums, of the newest version unless one is named."""
        query = f"?version={version}" if version else ""
        return self._json(f"/documents/{doc}/metadata/{query}")

    def lost(self, doc: int) -> bool:
        """Whether Paperless has lost the document's file: its metadata then
        gives the file no size. Nothing is downloaded."""
        return self.metadata(doc).get("original_size", 0) is None

    def root(self, doc: int) -> int:
        """The document an ID is now a version of."""
        answer = self._json(f"/documents/{doc}/root/")
        try:
            return int(answer["root_id"])
        except (KeyError, TypeError, ValueError):
            raise ApiError("Paperless answered without a root_id") from None

    def download(self, doc: int, original: bool, version: int | None = None) -> bytes:
        """The original as given to Paperless, or its archived PDF; of the
        newest version unless one is named."""
        query = [
            *(["original=true"] if original else []),
            *([f"version={version}"] if version else []),
        ]
        return self._get(
            f"/documents/{doc}/download/" + ("?" + "&".join(query) if query else ""),
            accept="*/*",
        )

    def why_missing(self, doc: int) -> str:
        """Why Paperless answered 404 about a document. A download answers it
        when Paperless has lost the file; the document's own page, both for
        no document and for one the token may not see -- and for an ID that
        was merged into another document as one of its versions."""
        try:
            self.document(doc)
        except Missing:
            pass
        else:
            return NO_FILE
        try:
            self.metadata(doc)
        except Forbidden:
            return "exists, but this token may not see it"
        except Missing:
            return "no such document"
        try:
            return f"is now a version of Paperless {self.root(doc)}; cite that"
        except ApiError:
            return "is now a version of another document"
