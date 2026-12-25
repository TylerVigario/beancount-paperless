# Guide

Everything beancount-paperless does, in detail. The [README](../README.md) has
how to install it, a quick start, every setting, and what to know about
security.

- [Citing](#citing)
- [Link mode](#link-mode)
- [Copy mode](#copy-mode)
- [Proving what is cited](#proving-what-is-cited)
- [When a command refuses or fails](#when-a-command-refuses-or-fails)

## Citing

A citation is the document's Paperless ID, never a path: Paperless renames and
re-files a document whenever its fields change, and an ID does not move.

- `paperless: 42` goes on an entry, or on one posting when the document belongs
  to that posting alone.
- For more than one, add `paperless-2: 43`, `paperless-3: 44`, and so on, the
  way Fava reads `document-2:`.
- An ID is a bare whole number. `paperless: "42"`, `paperless: 42.0` and
  `paperless: TRUE` are errors on their entry, and so is a key that looks meant
  as a citation and is not, such as `paperless2:`.

### Documents no entry can carry

Some documents have no entry to go on: a statement with no balance assertion, a
bill for nothing, a receipt for a purchase the ledger never recorded. Register
one instead, with why, so every document is either cited or explained:

```beancount
2026-03-13 custom "paperless-uncited" 43 Liabilities:Card "statement; no assertion this cycle"
```

The account is optional, but must be one the ledger opens or, with Beancount's
`auto_accounts`, one another entry uses. A document both cited and registered is
an error.

In copy mode a registered document is shown under its account, tagged
`#uncited`, and left unlinked, so Fava's journal shows it there.

## Link mode

With only a `url`, each citation gains a link to its document's page in
Paperless, which Fava shows as a link:

```beancount
  paperless: 42
  paperless-url: "https://paperless.example.com/documents/42"   ; added
```

Nothing is copied and nothing is fetched while the ledger loads, so the ledger
loads the same with Paperless switched off. Opening a link goes through
Paperless's own login, so its users and permissions still decide who sees what.

If Paperless is served under a subpath, include it in `url`.

## Copy mode

Add a `cache`, a folder of its own, and fill it:

```beancount
plugin "beancount_paperless" "{'url': 'https://paperless.example.com',
                               'cache': '.paperless'}"
plugin "fava.plugins.link_documents"
```

```sh
export BEANCOUNT_PAPERLESS_TOKEN=...   # or 'token_file' on the plugin line
beancount-paperless sync books.beancount
```

### What `sync` does

`sync` copies each document the ledger cites or registers through Paperless's
API. It copies only those, not the whole library. It checks each against the
checksum Paperless recorded for it, and removes any the ledger has let go of.

It refuses a folder that already holds files but no cache of its own. Once the
folder is its cache it replaces and removes only files it put there, so a file
of anyone else's left in it stays. If one has the name a document needs, such as
`43.pdf`, that document fails until the file is moved.

When the cache changes, `sync` touches the ledger file, so Beancount's own cache
and a running Fava both load again. Fava never reloads an encrypted ledger, so
restart it instead.

You can stop `sync` at any point. The next one finishes the work, and touches the
ledger if the stopped one didn't get to. A file it was part way through writing
stays hidden in the cache until a run at least an hour later clears it.

### What Fava shows

The plugin makes each citation a Document entry that Fava serves itself, under
the account it belongs to and carrying `paperless-id`, `paperless-title` and
`paperless-url`. It also adds `document-paperless-42: "42.pdf"` to the citing
entry or posting, which Fava shows as a link. Citations on postings open from
Fava 1.31 on.

`link_documents`, loaded after the plugin, links each entry and its document both
ways and tags the document `#linked`, which Fava's journal hides by default.

With the cache in place, a citation it cannot serve is an error that `sync`
mends: an ID the cache does not hold, because it is wrong or was cited since the
last `sync`, or a file gone from the cache. It still gets its `paperless-url`. A
cache with no index judges nothing, so the ledger loads clean where Paperless
cannot be reached.

### Which account a document is shown under

- **Cited on a posting:** that posting's account.
- **Cited on a balance assertion, a note or any other entry with one account:**
  that account.
- **Cited on a transaction:** the first of these that applies:
  1. the account a balance assertion elsewhere cites the same document for, since
     it is that account's statement;
  2. the first income or expense the entry records;
  3. its first posting.
- **Cited on an entry with no account,** such as an event or a commodity: none.
  A Beancount document must have an account, so this citation gets its
  `paperless-url` and no document. To see the document in Fava, cite it on a
  `note` instead.

Cite on the posting to choose. A document is dated as Paperless dates it, but
never before its account opens.

### On the same machine as Paperless

`'originals': '/path/to/media/documents/originals'` makes `sync` link to
Paperless's own files instead of copying them, after checking them against
Paperless's checksums. Paperless renames a file when its fields change; until the
next `sync`, that citation is an error.

### The searchable PDF

`'version': 'archive'` takes Paperless's searchable PDF instead of the original
as it was given, where Paperless made one.

## Proving what is cited

Paperless can add a version to a document, as rotating a page does, or put a new
file behind an ID. To know when that happens, set a `lock` file on the plugin
line, such as `'lock': 'paperless.lock'`, and commit it beside the ledger:

```sh
beancount-paperless lock  books.beancount
beancount-paperless check books.beancount
```

`lock` records the version each document was cited at and its file's checksum.

`check` proves Paperless still has every document cited or registered, and its
file, and, with a lock, that it still holds that version and that file. When it
doesn't, `check` says which it is: a newer version was added, the version cited
was deleted, or the file is different.

After looking, `lock --accept 42` records it again. An ID the ledger doesn't cite
or register, such as a mistyped one, is refused, and the lock stays as it was.

Without a lock, `check` proves only that Paperless has the document and its file.

`check` goes by the checksum Paperless recorded, and doesn't download each file to
work it out again. So it doesn't notice a file damaged or altered on Paperless's
own disk. Paperless's
[sanity checker](https://docs.paperless-ngx.com/administration/#sanity-checker)
finds those.

A lock naming an ID twice, as a merge that kept both sides would, is refused
until one row is chosen.

A lock made before Paperless 3, which recomputed every checksum as SHA-256, still
holds: where the algorithms differ, `check` fetches the file and hashes it the
old way.

## When a command refuses or fails

Each command loads the ledger as Beancount does, and refuses one with an error
that may hide what it cites. A typo can drop its whole entry, citations and all,
and a plugin that did not run, or that the command cannot import, may have made
entries that cite. So a typo cannot unlock a document or empty the cache.

Errors known to leave every entry in place don't stop a command:

- a failed balance assertion or pad;
- a failed validation;
- a deprecated option;
- a document not matched to an entry;
- what Beancount's own checking plugins report;
- a cache behind the ledger, which `sync` mends.

Each command proves the address and the token with one request before anything
else. When a document is unavailable it says why: no such document, one the token
may not see, an ID now merged into another document as one of its versions, or a
file Paperless has lost. If asking why fails, it says that the document was not
found and what failed.

| Exit status | |
|---|---|
| 0 | Every document passed. |
| 1 | A document failed. Each one is named. |
| 2 | The command could not run, or could not finish. It says why. |
