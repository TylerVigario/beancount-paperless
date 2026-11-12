"""beancount-paperless: fill the cache, and prove what the ledger cites.

    beancount-paperless sync  LEDGER
    beancount-paperless lock  LEDGER [--accept ID ...]
    beancount-paperless check LEDGER

Each reads its settings from the ledger's own `plugin "beancount_paperless"`
line, and the Paperless API token from BEANCOUNT_PAPERLESS_TOKEN or the line's
`token_file`.

  sync   Copy every document the ledger cites into the cache, checking each
         against the checksum Paperless records, and drop any it no longer
         cites. With `originals`, link to Paperless's own files instead.
  lock   Record in the `lock` file the checksum of each cited document not
         yet in it. --accept ID records an ID's current checksum again, after
         a change to it has been looked at.
  check  Prove every cited document still exists in Paperless and, with a
         lock, still holds the file it was cited for. Paperless can put a new
         file behind an existing ID; a citation is only as good as this.

Every one exits non-zero if anything failed, and names what.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from beancount import loader

from beancount_paperless import cache as cache_
from beancount_paperless.citations import cited_ids
from beancount_paperless.client import Missing, Paperless, PaperlessError, digest
from beancount_paperless.config import Config, ConfigError, from_options

TOKEN_ENV = "BEANCOUNT_PAPERLESS_TOKEN"
LOCK_HEADER = ("# Paperless documents this ledger cites, and the checksum of the\n"
               "# file each citation saw. Written by `beancount-paperless lock`;\n"
               "# never by hand.\n")


class Failure(Exception):
    """A reason the command cannot run at all."""


def ledger(path: str) -> tuple[list, Config]:
    entries, _errors, options_map = loader.load_file(os.path.abspath(path))
    if not options_map.get("filename"):
        raise Failure(f"cannot read {path}")
    try:
        return entries, from_options(options_map)
    except ConfigError as exc:
        raise Failure(str(exc)) from None


def client(cfg: Config) -> Paperless:
    if not cfg.url:
        raise Failure("the plugin line needs a 'url' to reach Paperless")
    token = os.environ.get(TOKEN_ENV)
    if not token and cfg.token_file:
        try:
            token = cfg.token_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise Failure(f"cannot read token_file {cfg.token_file}: {exc.strerror}") from None
    if not token:
        raise Failure(f"no Paperless API token: set {TOKEN_ENV} or the plugin "
                      f"line's 'token_file'")
    return Paperless(cfg.url, token)


def extension(name: str | None, fallback: str) -> str:
    suffix = Path(name or "").suffix.lower()
    return suffix if suffix[1:].isalnum() else fallback


def sync(entries: list, cfg: Config, paperless: Paperless) -> int:
    if cfg.cache is None:
        raise Failure("the plugin line needs a 'cache' for sync to fill")
    old = cache_.load(cfg.cache) or {}
    documents, failed = {}, []
    tally = {"fetched": 0, "linked": 0, "unchanged": 0}
    for doc in sorted(cited_ids(entries)):
        try:
            info = paperless.document(doc)
            meta = paperless.metadata(doc)
            archive = cfg.version == "archive" and meta.get("has_archive_version")
            if archive:
                checksum, name = meta["archive_checksum"], f"{doc}.pdf"
            else:
                checksum = meta["original_checksum"]
                name = f"{doc}{extension(meta.get('original_filename'), '.bin')}"
            target = cfg.cache / name
            if cfg.originals and not archive:
                source = cfg.originals / meta["media_filename"]
                if digest(source.read_bytes(), checksum) != checksum:
                    raise PaperlessError(f"{source} does not match Paperless's checksum")
                if not (target.is_symlink() and os.readlink(target) == str(source)):
                    cfg.cache.mkdir(parents=True, exist_ok=True)
                    tmp = cfg.cache / f".{name}.tmp"
                    if tmp.is_symlink() or tmp.exists():
                        tmp.unlink()
                    os.symlink(source, tmp)
                    os.replace(tmp, target)
                    tally["linked"] += 1
                else:
                    tally["unchanged"] += 1
            elif (target.is_file() and not target.is_symlink()
                  and digest(target.read_bytes(), checksum) == checksum):
                tally["unchanged"] += 1
            else:
                body = paperless.download(doc, original=not archive)
                if digest(body, checksum) != checksum:
                    raise PaperlessError("the download does not match Paperless's checksum")
                cfg.cache.mkdir(parents=True, exist_ok=True)
                tmp = cfg.cache / f".{name}.tmp"
                tmp.write_bytes(body)
                os.replace(tmp, target)
                tally["fetched"] += 1
            documents[str(doc)] = {"title": info.get("title"),
                                   "created": str(info.get("created", ""))[:10],
                                   "file": name, "checksum": checksum}
        except Missing:
            failed.append(f"Paperless {doc}: no such document, or not one this token may see")
        except (PaperlessError, OSError, KeyError) as exc:
            failed.append(f"Paperless {doc}: {exc}")
            if str(doc) in old:
                documents[str(doc)] = old[str(doc)]

    keep = {d["file"] for d in documents.values()}
    removed = 0
    for path in cache_.managed(cfg.cache):
        if path.name not in keep:
            path.unlink()
            removed += 1
    cache_.save(cfg.cache, documents)

    for line in failed:
        print("FAIL", line, file=sys.stderr)
    print(f"sync: {len(documents)} cited, {tally['fetched']} fetched, "
          f"{tally['linked']} linked, {tally['unchanged']} unchanged, "
          f"{removed} removed, {len(failed)} failed")
    return 1 if failed else 0


def read_lock(path: Path) -> dict[int, tuple[str, str]]:
    if not path.exists():
        return {}
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            doc, checksum, title = (line.split("\t") + ["", ""])[:3]
            rows[int(doc)] = (checksum, title)
    return rows


def lock(entries: list, cfg: Config, paperless: Paperless, accept: list[int]) -> int:
    if cfg.lock is None:
        raise Failure("the plugin line needs a 'lock' file to write")
    have = read_lock(cfg.lock)
    cited = cited_ids(entries)
    rows, failed, added = {}, [], 0
    for doc in sorted(cited):
        if doc in have and doc not in accept:
            rows[doc] = have[doc]
            continue
        try:
            checksum = paperless.metadata(doc)["original_checksum"]
            title = paperless.document(doc).get("title") or ""
        except Missing:
            failed.append(f"Paperless {doc}: no such document")
            continue
        except (PaperlessError, KeyError) as exc:
            failed.append(f"Paperless {doc}: {exc}")
            continue
        rows[doc] = (checksum, " ".join(title.split()))
        added += 1
    dropped = len(set(have) - cited)
    cfg.lock.parent.mkdir(parents=True, exist_ok=True)
    tmp = cfg.lock.with_name(f".{cfg.lock.name}.tmp")
    tmp.write_text(LOCK_HEADER + "".join(
        f"{doc}\t{checksum}\t{title}\n" for doc, (checksum, title) in sorted(rows.items())),
        encoding="utf-8")
    os.replace(tmp, cfg.lock)
    for line in failed:
        print("FAIL", line, file=sys.stderr)
    print(f"lock: {len(rows)} cited documents, {added} newly recorded, "
          f"{dropped} no longer cited, {len(failed)} failed")
    return 1 if failed else 0


def check(entries: list, cfg: Config, paperless: Paperless) -> int:
    pinned = read_lock(cfg.lock) if cfg.lock else None
    failed, cited = [], sorted(cited_ids(entries))
    for doc in cited:
        try:
            checksum = paperless.metadata(doc)["original_checksum"]
        except Missing:
            failed.append(f"Paperless {doc}: no such document, or not one this token may see")
            continue
        except (PaperlessError, KeyError) as exc:
            failed.append(f"Paperless {doc}: {exc}")
            continue
        if pinned is None:
            continue
        if doc not in pinned:
            failed.append(f"Paperless {doc}: cited but not locked; run beancount-paperless lock")
        elif pinned[doc][0] != checksum:
            failed.append(f"Paperless {doc}: holds a different file from the one it "
                          f"was cited for; look, then lock --accept {doc}")
    for line in failed:
        print("FAIL", line, file=sys.stderr)
    print(f"check: {len(cited)} cited documents, {len(failed)} failed")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="beancount-paperless",
        description="Fill the cache of, and prove, the Paperless documents a "
                    "Beancount ledger cites.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("sync", "copy the cited documents into the cache"),
                       ("lock", "record each cited document's checksum"),
                       ("check", "prove each cited document is unchanged")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("ledger")
        if name == "lock":
            sub.add_argument("--accept", type=int, action="append", default=[],
                             metavar="ID", help="record this ID's checksum again")
    args = parser.parse_args(argv)
    try:
        entries, cfg = ledger(args.ledger)
        paperless = client(cfg)
        if args.command == "sync":
            return sync(entries, cfg, paperless)
        if args.command == "lock":
            return lock(entries, cfg, paperless, args.accept)
        return check(entries, cfg, paperless)
    except Failure as exc:
        print(f"beancount-paperless: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
