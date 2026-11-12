# beancount-paperless

Cite the documents you keep in [Paperless-ngx](https://docs.paperless-ngx.com/)
from a [Beancount](https://beancount.github.io/) ledger, by document ID, and
open them from [Fava](https://beancount.github.io/fava/).

```beancount
plugin "beancount_paperless" "{'url': 'https://paperless.example.com'}"

2026-03-07 * "Hardware store" "Cable and connectors"
  paperless: 42
  Expenses:Materials        64.98 USD
  Liabilities:Card
```

A citation is the document's Paperless ID, never a path: Paperless renames
and re-files a document whenever its fields change, and an ID does not move.

## Install

```sh
pip install beancount-paperless
```

## Citing

- `paperless: 42` on an entry, or on one posting when the document belongs
  to that posting alone.
- More than one: `paperless-2: 43`, `paperless-3: 44`, … — the way Fava reads
  `document-2:`.
- An ID is a bare whole number. `paperless: "42"`, `paperless: 4.5` and
  `paperless: TRUE` are errors on their entry.

A document no entry can carry — a statement with no balance assertion, a bill
for nothing, a receipt for a purchase the ledger never recorded — can be
registered instead, with why, so every document is either cited or explained:

```beancount
2026-03-13 custom "paperless-uncited" 43 Liabilities:Card "statement; no assertion this cycle"
```

The account is optional. A document both cited and registered is an error.

## Link mode — the default

With only a `url`, each citation gains a link to its document's page in
Paperless, which Fava shows as a link:

```beancount
  paperless: 42
  paperless-url: "https://paperless.example.com/documents/42"   ; added
```

Nothing is copied and nothing is fetched while the ledger loads, so the
ledger loads the same with Paperless switched off. Opening a link goes through
Paperless's own login, so its users and permissions still decide who sees what.

## Copy mode — documents inside Fava

Add a `cache`, and fill it:

```beancount
plugin "beancount_paperless" "{'url': 'https://paperless.example.com',
                               'cache': '.paperless'}"
```

```sh
export BEANCOUNT_PAPERLESS_TOKEN=...   # or 'token_file' on the plugin line
beancount-paperless sync books.beancount
```

`sync` copies each document the ledger cites — only those, not the whole
library — through Paperless's API, checks each against the checksum Paperless
recorded for it, and removes any the ledger no longer cites. The plugin then
makes each citation a Document entry Fava serves itself, under the account it
belongs to, and adds `document-paperless: "42.pdf"` to the citing entry. With
the cache in place, an ID it does not hold is an error: the ID is wrong, or
`sync` has not run since it was cited. A cache with no index judges nothing.

Load Fava's `link_documents` after it to link each entry and its document both
ways:

```beancount
plugin "beancount_paperless" "{'url': '...', 'cache': '.paperless'}"
plugin "fava.plugins.link_documents"
```

**Which account a document is shown under.** A citation on a posting: that
posting's account. On a balance assertion: its account. On a transaction: the
account a balance assertion elsewhere cites the same document for — it is that
account's statement — or else the first income or expense the entry records,
or else its first posting. Cite on the posting to choose.

**On the same machine as Paperless**, `'originals': '/path/to/media/documents/originals'`
makes `sync` link to Paperless's own files instead of copying them, after
checking them against Paperless's checksums.

`'version': 'archive'` takes Paperless's searchable PDF instead of the
original as it was given.

## Proving what is cited

```sh
beancount-paperless lock  books.beancount        # with 'lock': 'paperless.lock'
beancount-paperless check books.beancount
```

Paperless can put a new file behind an existing ID. `lock` records each cited
document's checksum in the `lock` file, committed beside the ledger; `check`
proves every cited document still exists and still holds the file it was cited
for, and exits non-zero naming any that does not. After looking at a change,
`lock --accept 42` records the new checksum. Without a lock, `check` proves
existence only.

## Configuration

| Key | |
|---|---|
| `url` | Paperless's address. Citations link to it; the command line reaches its API there. |
| `cache` | Where `sync` keeps the cited documents. Turns on copy mode. |
| `originals` | Paperless's originals folder, when on the same machine: link, do not copy. |
| `version` | `original` (the default) or `archive`. |
| `lock` | The file `lock` writes and `check` proves. |
| `token_file` | A file holding a Paperless API token. `BEANCOUNT_PAPERLESS_TOKEN` overrides it. |

Relative paths are taken from the ledger's folder. The token is never read
from the ledger, never printed, and never written anywhere.

## Security

Fava has no login of its own. In copy mode, every document the ledger cites
can be downloaded by anyone who can reach Fava, whatever Paperless's own
permissions say. Fava serves only files a Document entry names, so this is
limited to what the ledger cites — but put Fava behind authentication, or use
link mode, if that matters.

## License

GPL-2.0-or-later. A Beancount plugin runs inside Beancount, which is
GPL-2.0-only.
