"""The plugin's configuration: the string on its `plugin` line.

    plugin "beancount_paperless" "{'url': 'https://paperless.example.com',
                                   'cache': '.paperless'}"

It is a Python dict literal, as Beancount plugins' configurations usually are.
The same line configures the command line tool, which reads it from the
ledger, so there is one place to set anything.
"""

from __future__ import annotations

import ast
import os
import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

PLUGIN = "beancount_paperless"
KEYS = {"url", "cache", "originals", "lock", "token_file", "version"}
# Beancount reads a backslash as an escape, and Python then reads what is left.
SLASHES = "write paths with forward slashes, as 'C:/Users/me/paperless'"


class ConfigError(ValueError):
    """The plugin line's configuration cannot be used."""


@dataclass(frozen=True)
class Config:
    """What the plugin line says.

    url         Paperless's address. Each citation links to its document there.
    cache       Where `sync` keeps copies of the cited documents. With it, Fava
                shows them itself and an ID Paperless does not hold is an error.
    originals   Paperless's own originals folder, when it is on this machine:
                `sync` links to the files there instead of copying them.
    lock        The file `lock` writes and `check` proves: each cited
                document's checksum as it was when it was cited.
    token_file  A file holding a Paperless API token, for the command line
                tool. BEANCOUNT_PAPERLESS_TOKEN overrides it.
    version     "original", the file as it was given to Paperless, or
                "archive", Paperless's searchable PDF of it.
    """

    url: str | None = None
    cache: Path | None = None
    originals: Path | None = None
    lock: Path | None = None
    token_file: Path | None = None
    version: str = "original"


def _path(value: object, key: str, base: Path | None) -> Path:
    if not isinstance(value, str) or not value:
        raise ConfigError(f"'{key}' must be a path")
    if any(ord(c) < 32 for c in value):
        raise ConfigError(f"'{key}' holds a control character; {SLASHES}")
    path = Path(os.path.expanduser(value))
    if path.is_absolute():
        return path
    if base is None:
        raise ConfigError(
            f"'{key}' must be a full path, not {value!r}, in an encrypted ledger "
            f"or any loaded as text: Beancount does not say what folder it is in"
        )
    return base / path


def _url(value: object) -> str:
    """Paperless's address, which may include the subpath it is served under."""
    message = (
        "'url' must be an http:// or https:// address, as "
        "'https://host/paperless', with no space, '?' or '#'"
    )
    # On the text as given: urlsplit drops some of these, and an empty query or
    # fragment, but a link made from the text would still hold them.
    if not isinstance(value, str) or re.search(r"[\s\x00-\x1f\x7f?#]", value):
        raise ConfigError(message)
    try:
        parts = urlsplit(value)
        parts.port  # noqa: B018 -- raises ValueError on a malformed port
    except ValueError:
        raise ConfigError(message) from None
    if "@" in parts.netloc:
        raise ConfigError(
            "'url' must not hold a user name or password: every link would show it"
        )
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError(message)
    return value.rstrip("/")


def parse(text: str | None, base: Path | None) -> Config:
    """The configuration a plugin line's string gives, with relative paths
    taken from base, the folder of the ledger that carries the line, and
    refused where that is not known."""
    if not text:
        raise ConfigError(
            "beancount_paperless needs a configuration: at least a 'url' or "
            "a 'cache', as plugin \"beancount_paperless\" \"{'url': '...'}\""
        )
    try:
        with warnings.catch_warnings():  # an invalid escape is a warning, not an error
            warnings.simplefilter("ignore")
            raw = ast.literal_eval(text)
    except Exception as exc:  # noqa: BLE001 -- literal_eval raises more than it documents
        hint = f"; {SLASHES}" if "\\" in text else ""
        raise ConfigError(
            f"the configuration is not a Python dict: {exc}{hint}"
        ) from None
    if not isinstance(raw, dict):
        raise ConfigError("the configuration must be a dict")
    unknown = sorted(str(k) for k in raw if k not in KEYS)
    if unknown:
        raise ConfigError(f"unknown configuration keys: {', '.join(unknown)}")

    url = raw.get("url")
    if url is not None:
        url = _url(url)
    version = raw.get("version", "original")
    if version not in ("original", "archive"):
        raise ConfigError("'version' must be 'original' or 'archive'")
    config = Config(
        url=url,
        cache=_path(raw["cache"], "cache", base) if "cache" in raw else None,
        originals=_path(raw["originals"], "originals", base)
        if "originals" in raw
        else None,
        lock=_path(raw["lock"], "lock", base) if "lock" in raw else None,
        token_file=_path(raw["token_file"], "token_file", base)
        if "token_file" in raw
        else None,
        version=version,
    )
    if config.url is None and config.cache is None:
        raise ConfigError("the configuration needs a 'url' or a 'cache'")
    return config


def from_options(options_map: dict) -> Config:
    """The configuration a loaded ledger's own plugin line gives."""
    lines = [c for name, c in options_map.get("plugin", []) if name == PLUGIN]
    if not lines:
        raise ConfigError(f'the ledger does not load plugin "{PLUGIN}"')
    return parse(lines[0], base_of(options_map))


def base_of(options_map: dict) -> Path | None:
    """The folder of the ledger file, which relative paths are taken from, or
    None for a ledger loaded as text. Beancount decrypts an encrypted ledger
    and loads its text, so no plugin learns where it is; the folder a command
    or Fava happens to run in is not it."""
    path = Path(options_map.get("filename") or "")
    return path.parent if path.is_file() else None
