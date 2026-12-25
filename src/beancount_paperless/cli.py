"""beancount-paperless: fill the cache, and prove what the ledger cites.

    beancount-paperless sync  LEDGER
    beancount-paperless lock  LEDGER [--accept ID ...]
    beancount-paperless check LEDGER

Each reads its settings from the ledger's own `plugin "beancount_paperless"`
line, and the Paperless API token from BEANCOUNT_PAPERLESS_TOKEN or the line's
`token_file`. Each refuses a ledger that does not load cleanly enough to say
what it cites, and proves the address and the token with one request before
anything else.

  sync   Copy every document the ledger cites or registers into the cache,
         checking each against the checksum Paperless records, and drop any
         it no longer does. With `originals`, link to Paperless's own files
         instead. When the cache changes it touches the ledger, so Beancount's
         cache and a running Fava both load again.
  lock   Record in the `lock` file, for each such document not yet in it,
         the version cited and its checksum. --accept ID records an ID again,
         after a change to it has been looked at; one the ledger does not cite
         or register is refused.
  check  Prove Paperless still has every such document and its file and, with
         a lock, still holds the version and the file it was cited for.
         Paperless can add a version to a document, or put a new file behind
         an ID; a citation is only as good as this. It goes by the checksum
         Paperless recorded, and fetches a file only where a lock was made
         with another algorithm.

Every one names each document that failed. It exits 1 if any did, and 2 if it
could not run, or could not finish.
"""

from __future__ import annotations

import argparse
import contextlib
import mimetypes
import os
import re
import secrets
import sys
from pathlib import Path

from beancount import loader
from beancount.loader import LoadError

from beancount_paperless import cache as cache_
from beancount_paperless.citations import accounted, cited_ids
from beancount_paperless.client import (
    ALGORITHMS,
    NO_FILE,
    ApiError,
    Forbidden,
    Missing,
    Paperless,
    Unauthorized,
    algorithm,
    digest,
)
from beancount_paperless.config import Config, ConfigError, from_options

TOKEN_ENV = "BEANCOUNT_PAPERLESS_TOKEN"
LOCK_HEADER = (
    "# Paperless documents this ledger cites or registers: ID, the version\n"
    "# cited, and the checksum of its file. Written by `beancount-paperless\n"
    "# lock`; never by hand.\n"
)
# A lock row's fields, each matched whole: the ID, the version cited (empty in a
# lock made before Paperless kept versions), and the checksum, its algorithm's
# name and that algorithm's number of lowercase hex digits, as Paperless gives it.
ID = re.compile(r"[1-9][0-9]*")
CHECKSUM = re.compile(
    "|".join(f"{name}:[0-9a-f]{{{length}}}" for length, name in ALGORITHMS.items())
)
# What a Paperless answer not shaped as Paperless's raises when it is read.
UNEXPECTED = (KeyError, TypeError, AttributeError, ValueError)


class Failure(Exception):
    """A reason the command cannot run at all."""


# The errors known to leave every entry Beancount read where it was: a balance
# assertion or a pad that failed, a validation, a document not matched to an
# entry, a deprecated option, what Beancount's own checking plugins report,
# each of which returns every entry it is given, and this plugin's own word that
# the cache has fallen behind, which sync mends. Any other error may mean the
# ledger does not say all it cites: a typo the lexer rejects, an entry that
# does not parse or book, drops the whole entry, citations and all; a citation
# written wrong is not read; and a plugin that did not run may have made
# entries that cite. An error from somewhere else is one of those until it is
# shown to be harmless, so that a new kind of error cannot empty the cache.
# Each is named where it is defined: Beancount 3.0 reported a failed balance
# assertion with a type of ops.balance's own, which 3.1 moved to interpolate.
HARMLESS = frozenset(
    {
        "beancount.core.compare.CompareError",
        "beancount.core.interpolate.BalanceError",
        "beancount.ops.balance.BalanceError",
        "beancount.ops.documents.DocumentError",
        "beancount.ops.pad.PadError",
        "beancount.ops.validation.ValidationError",
        "beancount.parser.grammar.DeprecatedError",
        "beancount.plugins.check_average_cost.MatchBasisError",
        "beancount.plugins.check_commodity.CheckCommodityError",
        "beancount.plugins.check_commodity.ConfigError",
        "beancount.plugins.coherent_cost.CoherentCostError",
        "beancount.plugins.commodity_attr.CommodityError",
        "beancount.plugins.commodity_attr.ConfigError",
        "beancount.plugins.implicit_prices.ImplicitPriceError",
        "beancount.plugins.leafonly.LeafOnlyError",
        "beancount.plugins.nounused.UnusedAccountError",
        "beancount.plugins.onecommodity.OneCommodityError",
        "beancount.plugins.sellgains.SellGainsError",
        "beancount.plugins.unique_prices.UniquePricesError",
        "beancount_paperless.plugin.CacheError",
        "fava.plugins.link_documents.DocumentError",
    }
)
# How Beancount reports a plugin it could not import, followed by the traceback.
UNIMPORTED = re.compile(r'Error importing "([^"]+)"')


def hides_citations(error) -> bool:
    """Whether an error may mean the ledger does not say all it cites: any but
    those known to leave every entry where it was."""
    kind = type(error)
    return f"{kind.__module__}.{kind.__qualname__}" not in HARMLESS


def described(error) -> str:
    """An error as the command prints it. A plugin that could not be imported
    is named, without the traceback Beancount gives with it."""
    unimported = isinstance(error, LoadError) and UNIMPORTED.match(error.message)
    if unimported:
        return (
            f"the plugin {unimported[1]} cannot be imported here: install it"
            " where beancount-paperless is installed"
        )
    return error.message


def ledger(path: str) -> tuple[list, Config, Path]:
    filename = Path(os.path.abspath(path))
    if not filename.is_file():
        raise Failure(f"no ledger at {path}")
    entries, errors, options_map = loader.load_file(str(filename))
    blocking = [e for e in errors if hides_citations(e)]
    if blocking:
        for e in blocking:
            where = e.source or {}
            print(
                f"{where.get('filename', '?')}:{where.get('lineno', '?')}: {described(e)}",
                file=sys.stderr,
            )
        raise Failure(
            "the ledger has errors that may hide what it cites; fix those first"
        )
    try:
        return entries, from_options(options_map), filename
    except ConfigError as exc:
        raise Failure(str(exc)) from None


def client(cfg: Config) -> Paperless:
    if not cfg.url:
        raise Failure("the plugin line needs a 'url' to reach Paperless")
    token = (os.environ.get(TOKEN_ENV) or "").strip()
    if not token and cfg.token_file:
        try:
            # utf-8-sig: an editor may begin the file with a byte-order mark,
            # which no token holds.
            token = cfg.token_file.read_text(encoding="utf-8-sig").strip()
        except OSError as exc:
            raise Failure(
                f"cannot read token_file {cfg.token_file}: {exc.strerror}"
            ) from None
        except UnicodeDecodeError:
            raise Failure(f"token_file {cfg.token_file} is not UTF-8 text") from None
    if not token:
        raise Failure(
            f"no Paperless API token: set {TOKEN_ENV} or the plugin line's 'token_file'"
        )
    paperless = Paperless(cfg.url, token)
    try:
        paperless.probe()
    except Unauthorized:
        raise Failure("Paperless refused the token") from None
    except Forbidden:
        raise Failure("this token's user may not view documents") from None
    except Missing:
        raise Failure(f"no Paperless API at {cfg.url}/api/; check 'url'") from None
    except ApiError as exc:
        raise Failure(str(exc)) from None
    return paperless


def counted(entries: list) -> str:
    """How many documents the ledger cites, and how many it registers: the
    two are told apart, since a registered one is not cited."""
    cited, registered = accounted(entries)
    return f"{len(cited)} cited and {len(registered)} registered"


def explain(paperless: Paperless, doc: int, exc: ApiError) -> str:
    if isinstance(exc, Unauthorized):
        raise Failure("Paperless refused the token")
    if isinstance(exc, Forbidden):
        return "exists, but this token may not see it"
    if isinstance(exc, Missing):
        try:
            return paperless.why_missing(doc)
        except Unauthorized:
            raise Failure("Paperless refused the token") from None
        except ApiError as why:
            # Asking failed, so the 404 says only that it was not found.
            return f"not found, and asking Paperless why failed: {why}"
    return str(exc)


def extension(meta: dict) -> str:
    suffix = Path(meta.get("original_filename") or "").suffix.lower()
    if not cache_.EXTENSION.fullmatch(suffix):
        suffix = mimetypes.guess_extension(meta.get("original_mime_type") or "") or ""
    return suffix if cache_.EXTENSION.fullmatch(suffix) else ".bin"


def _links_to(link: Path, source: Path) -> bool:
    """Whether link is a symbolic link to source. Windows reads a link back
    by the name it stores it under, which names the same path: `\\\\?\\` before
    a drive, and `\\\\?\\UNC\\` in place of a share's `\\\\`. CPython's
    ntpath.realpath undoes both the same way."""
    if not link.is_symlink():
        return False
    target = os.readlink(link)
    if target.startswith("\\\\?\\UNC\\"):
        target = "\\\\" + target[len("\\\\?\\UNC\\") :]
    else:
        target = target.removeprefix("\\\\?\\")
    return Path(target) == source


def _link(folder: Path, name: str, source: Path) -> None:
    tmp = folder / f".{name}.{secrets.token_hex(8)}.tmp"
    os.symlink(source, tmp)
    try:
        os.replace(tmp, folder / name)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _someone_elses(target: Path, checksum: str) -> bool:
    """Whether something the index does not name is at target, and is not the
    document. A run killed before it wrote its index leaves files no index
    names, but each is the document, so the next run takes it up."""
    if not os.path.lexists(target):
        return False
    try:
        return digest(target.read_bytes(), algorithm(checksum)) != checksum
    except OSError:
        return True


def fetch(
    paperless: Paperless, cfg: Config, doc: int, tally: dict, named: str | None
) -> dict:
    """Put a document in the cache, and give its row of the index. `named` is
    the file the index names for it now: any other is not sync's to replace."""
    info = paperless.document(doc)
    meta = paperless.metadata(doc)
    archive = cfg.version == "archive" and bool(meta.get("has_archive_version"))
    if archive:
        checksum, name = meta["archive_checksum"], f"{doc}.pdf"
    else:
        checksum, name = meta["original_checksum"], f"{doc}{extension(meta)}"
    algo = algorithm(checksum)
    target = cfg.cache / name
    if name != named and _someone_elses(target, checksum):
        raise ApiError(
            f"{target} is in the way, and sync did not put it there; move it"
            f" out of the cache"
        )
    media = meta.get("media_filename")
    if cfg.originals and not archive and media:
        # The name is the server's: a file it names must be in its folder.
        source = Path(os.path.normpath(cfg.originals / media))
        if not source.is_relative_to(os.path.normpath(cfg.originals)):
            raise ApiError(f"Paperless names a file outside 'originals': {media!r}")
        if digest(source.read_bytes(), algo) != checksum:
            raise ApiError(f"{source} does not match Paperless's checksum")
        if _links_to(target, source):
            tally["unchanged"] += 1
        else:
            _link(cfg.cache, name, source)
            tally["linked"] += 1
    elif (
        target.is_file()
        and not target.is_symlink()
        and digest(target.read_bytes(), algo) == checksum
    ):
        tally["unchanged"] += 1
    else:
        body = paperless.download(doc, original=not archive)
        if digest(body, algo) != checksum:
            raise ApiError("the download does not match Paperless's checksum")
        cache_.write(cfg.cache, name, body)
        tally["fetched"] += 1
    return {
        "title": info.get("title"),
        "created": str(info.get("created") or "")[:10],
        "file": name,
        "checksum": checksum,
    }


def _settle(cache: Path, old: dict, documents: dict, tally: dict) -> bool:
    """Remove each file the old index named and the new one does not, and save
    the new one; whether the cache changed at all in this run. The files go
    first: a run killed in between leaves a row to mend, not a file no index
    names."""
    keep = {d["file"] for d in documents.values()}
    for name in {d["file"] for d in old.values()} - keep:
        path = cache / name
        if path.is_symlink() or path.is_file():
            path.unlink()
            tally["removed"] += 1
    saved = cache_.save(cache, documents)
    return saved or any(tally[did] for did in ("fetched", "linked", "removed"))


def sync(entries: list, cfg: Config, paperless: Paperless, ledger_file: Path) -> int:
    if cfg.cache is None:
        raise Failure("the plugin line needs a 'cache' for sync to fill")
    if cfg.cache.exists() and not cfg.cache.is_dir():
        raise Failure(f"'cache' is not a folder: {cfg.cache}")
    foreign = cache_.foreign(cfg.cache)
    if foreign:
        raise Failure(
            f"{cfg.cache} holds files but no {cache_.INDEX} of a cache "
            f"({', '.join(foreign[:3])}{', …' if len(foreign) > 3 else ''}); "
            f"point 'cache' at a folder of its own"
        )
    old = cache_.load(cfg.cache)
    if old is None:  # a new cache: its index first, so the folder is known as one
        old = {}
        cache_.save(cfg.cache, old)
    cache_.tidy(cfg.cache)
    documents, failed = {}, []
    tally = {"fetched": 0, "linked": 0, "unchanged": 0, "removed": 0}
    try:
        for doc in sorted(cited_ids(entries)):
            try:
                named = old.get(str(doc), {}).get("file")
                documents[str(doc)] = fetch(paperless, cfg, doc, tally, named)
                continue
            except ApiError as exc:
                failed.append(f"Paperless {doc}: {explain(paperless, doc, exc)}")
            except OSError as exc:
                failed.append(f"Paperless {doc}: {type(exc).__name__}: {exc}")
            except UNEXPECTED as exc:
                failed.append(
                    f"Paperless {doc}: unexpected answer ({type(exc).__name__})"
                )
            if str(doc) in old:  # keep the copy it had, rather than none
                documents[str(doc)] = old[str(doc)]
    except BaseException:
        # Stopped part way: index all the folder holds, old and new, so the
        # next sync finds its own cache and removes nothing it should keep.
        with contextlib.suppress(OSError):
            if _settle(cfg.cache, old, {**old, **documents}, tally):
                os.utime(ledger_file)
        raise

    for line in failed:  # first, since what is left to do can fail too
        print("FAIL", line, file=sys.stderr)
    changed = _settle(cfg.cache, old, documents, tally)
    print(
        f"sync: {counted(entries)}; {tally['fetched']} fetched, "
        f"{tally['linked']} linked, {tally['unchanged']} unchanged, "
        f"{tally['removed']} removed, {len(failed)} failed"
    )
    if changed:
        try:
            os.utime(ledger_file)
        except OSError as exc:
            raise Failure(
                f"the cache has changed, but sync cannot touch {ledger_file}: "
                f"{exc.strerror}; until that file changes, Beancount and Fava may "
                f"go on showing what they had loaded"
            ) from None
    elif cache_.newer(cfg.cache, documents, ledger_file):
        with contextlib.suppress(OSError):  # an earlier run's to do, not a failure
            os.utime(ledger_file)
    return 1 if failed else 0


def read_lock(path: Path) -> dict[int, tuple[int | None, str, str]]:
    """The lock's rows: ID -> (version cited, `algorithm:checksum`, title).

    A row is tab-separated, its title last and left off when empty, so that
    an editor trimming trailing whitespace cannot break it. Any other row is
    refused by its line, never read as something near it."""
    try:
        # utf-8-sig: an editor may have saved it with a byte-order mark.
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise Failure(f"cannot read {path}: {exc.strerror}") from None
    except UnicodeDecodeError:
        raise Failure(f"{path} is not UTF-8 text") from None
    rows = {}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split("\t")
        if not (
            len(fields) in (3, 4)
            and ID.fullmatch(fields[0])
            and (fields[1] == "" or ID.fullmatch(fields[1]))
            and CHECKSUM.fullmatch(fields[2])
        ):
            raise Failure(f"{path}:{n}: not a lock row: {line[:60]!r}")
        doc, version = int(fields[0]), fields[1]
        if doc in rows:
            raise Failure(f"{path}:{n}: a second row for Paperless {doc}")
        rows[doc] = (
            int(version) if version else None,
            fields[2],
            fields[3] if len(fields) == 4 else "",
        )
    return rows


def lock_row(doc: int, version: int | None, checksum: str, title: str) -> str:
    fields = [str(doc), "" if version is None else str(version), checksum]
    return "\t".join([*fields, *([title] if title else [])]) + "\n"


def pin(paperless: Paperless, doc: int) -> tuple[int | None, str, str]:
    """What to record for a document: its newest version and that file's
    checksum. Before Paperless 3 there are no versions, only the file."""
    info = paperless.document(doc)
    versions = info.get("versions") or []
    if versions:
        version, checksum = versions[0]["id"], versions[0]["checksum"]
    else:
        version, checksum = None, paperless.metadata(doc)["original_checksum"]
    # Only what read_lock reads back is written: a row it refuses would stop
    # every lock and check after it until mended by hand.
    if version is not None and not (type(version) is int and version > 0):
        raise ApiError(f"unrecognised version {version!r}")
    recorded = f"{algorithm(checksum)}:{checksum}"
    if not CHECKSUM.fullmatch(recorded):
        raise ApiError(f"unrecognised checksum {checksum!r}")
    title = " ".join(str(info.get("title") or "").split())
    return version, recorded, title


def lock(entries: list, cfg: Config, paperless: Paperless, accept: list[int]) -> int:
    if cfg.lock is None:
        raise Failure("the plugin line needs a 'lock' file to write")
    have = read_lock(cfg.lock)
    cited = cited_ids(entries)
    # Most likely a mistyped ID: passed over, the document meant would be left
    # as it was, and the run would say nothing failed.
    unknown = sorted(set(accept) - cited)
    if unknown:
        raise Failure(
            f"--accept: the ledger does not cite or register Paperless "
            f"{', '.join(map(str, unknown))}; the lock is unchanged"
        )
    rows, failed, added = {}, [], 0
    for doc in sorted(cited):
        if doc in have and doc not in accept:
            rows[doc] = have[doc]
            continue
        try:
            rows[doc] = pin(paperless, doc)
            added += 1
            continue
        except ApiError as exc:
            failed.append(f"Paperless {doc}: {explain(paperless, doc, exc)}")
        except UNEXPECTED as exc:
            failed.append(f"Paperless {doc}: unexpected answer ({type(exc).__name__})")
        if doc in have:  # keep the row it had, rather than none
            rows[doc] = have[doc]
    for line in failed:  # first, since the file may not be written
        print("FAIL", line, file=sys.stderr)
    dropped = len(set(have) - cited)
    text = LOCK_HEADER + "".join(
        lock_row(doc, *row) for doc, row in sorted(rows.items())
    )
    # Where the lock is a link, the file it names: replacing the link itself
    # would leave that file, the one kept, as it was.
    target = Path(os.path.realpath(cfg.lock))
    try:
        cfg.lock.parent.mkdir(parents=True, exist_ok=True)
        cache_.write(target.parent, target.name, text.encode("utf-8"))
    except OSError as exc:
        raise Failure(f"cannot write {cfg.lock}: {exc.strerror}") from None
    print(
        f"lock: {counted(entries)}; {added} newly recorded, "
        f"{dropped} no longer cited or registered, {len(failed)} failed"
    )
    return 1 if failed else 0


def same_file(
    paperless: Paperless, doc: int, version: int | None, locked: str, current: str
) -> bool:
    """Whether the file Paperless holds now is the one the lock recorded.

    Paperless 3 recomputed every checksum as SHA-256, so a lock made before it
    may hold an MD5 of the same file. Then the file is fetched and hashed the
    old way, rather than every document being called changed."""
    name, hexdigest = locked.split(":", 1)
    if algorithm(current) == name:
        return current == hexdigest
    body = paperless.download(doc, original=True, version=version)
    return digest(body, name) == hexdigest


def verify(paperless: Paperless, doc: int, row: tuple | None) -> str | None:
    """What is wrong with a locked document now, if anything."""
    info = paperless.document(doc)
    if row is None:
        return "cited but not locked; run beancount-paperless lock"
    version, locked, _ = row
    advice = f"look, then lock --accept {doc}"
    versions = info.get("versions") or []
    if not versions:  # Paperless 2: one file per document
        current = paperless.metadata(doc)["original_checksum"]
        if same_file(paperless, doc, None, locked, current):
            return None
        return f"holds a different file from the one it was cited for; {advice}"
    newest = versions[0]
    if version is None:  # locked before Paperless kept versions: the root's file
        version = next((v["id"] for v in versions if v.get("is_root")), doc)
    cited = next((v for v in versions if v.get("id") == version), None)
    if cited is None:
        return f"the version cited ({version}) was deleted; {advice}"
    if not same_file(paperless, doc, version, locked, cited["checksum"]):
        return f"holds a different file from the one it was cited for; {advice}"
    if newest["id"] != version:
        return f"has a newer version than the one cited; {advice}"
    return None


def check(entries: list, cfg: Config, paperless: Paperless) -> int:
    pinned = read_lock(cfg.lock) if cfg.lock else None
    failed, cited = [], sorted(cited_ids(entries))
    for doc in cited:
        try:
            if pinned is None:
                paperless.document(doc)
                problem = None
            else:
                problem = verify(paperless, doc, pinned.get(doc))
            if problem is None and paperless.lost(doc):
                problem = NO_FILE
        except ApiError as exc:
            problem = explain(paperless, doc, exc)
        except UNEXPECTED as exc:
            problem = f"unexpected answer ({type(exc).__name__})"
        if problem:
            failed.append(f"Paperless {doc}: {problem}")
    for line in failed:
        print("FAIL", line, file=sys.stderr)
    print(f"check: {counted(entries)}; {len(failed)} failed")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="beancount-paperless",
        description="Fill the cache of, and prove, the Paperless documents a "
        "Beancount ledger cites.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("sync", "copy the cited documents into the cache"),
        ("lock", "record each cited document's version and checksum"),
        ("check", "prove each cited document is unchanged"),
    ):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("ledger")
        if name == "lock":
            sub.add_argument(
                "--accept",
                type=int,
                action="append",
                default=[],
                metavar="ID",
                help="record this ID again",
            )
    args = parser.parse_args(argv)
    try:
        entries, cfg, ledger_file = ledger(args.ledger)
        paperless = client(cfg)
        if args.command == "sync":
            return sync(entries, cfg, paperless, ledger_file)
        if args.command == "lock":
            return lock(entries, cfg, paperless, args.accept)
        return check(entries, cfg, paperless)
    except Failure as exc:
        print(f"beancount-paperless: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 -- exit 1 says a document failed; this is not that
        print(f"beancount-paperless: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
