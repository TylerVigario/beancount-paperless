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

Beancount 3, Python 3.11 or later. Written against Paperless-ngx 3; the
checksums and API of Paperless-ngx 2 are handled too.

## Install

```sh
pip install beancount-paperless
```

Install it where Fava and any other plugin the ledger loads are installed. Its
commands load the ledger as Beancount does, and refuse one with a plugin they
cannot import, since entries that plugin would have made may cite.

The `plugin` line must be in the top-level ledger file: Beancount ignores
plugin lines in included files.

## Citing

- `paperless: 42` on an entry, or on one posting when the document belongs
  to that posting alone.
- More than one: `paperless-2: 43`, `paperless-3: 44`, … — the way Fava reads
  `document-2:`.
- An ID is a bare whole number. `paperless: "42"`, `paperless: 42.0` and
  `paperless: TRUE` are errors on their entry, and so is a key that looks
  meant as a citation and is not, such as `paperless2:`.

A document no entry can carry — a statement with no balance assertion, a bill
for nothing, a receipt for a purchase the ledger never recorded — can be
registered instead, with why, so every document is either cited or explained:

```beancount
2026-03-13 custom "paperless-uncited" 43 Liabilities:Card "statement; no assertion this cycle"
```

The account is optional, but must be one the ledger opens. A document both
cited and registered is an error. In copy mode a registered document is shown
under its account, tagged `#uncited`, and left unlinked, so Fava's journal
shows it there.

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
If Paperless is served under a subpath, include it in `url`.

## Copy mode — documents inside Fava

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

`sync` copies each document the ledger cites or registers — only those, not
the whole library — through Paperless's API, checks each against the checksum
Paperless recorded for it, and removes any the ledger has let go of. It
refuses a folder that already holds files but no cache of its own, and once
the folder is its cache it removes only files it put there, so a file of
anyone else's left in it stays. When the cache changes it touches the ledger
file, so Beancount's own cache and a running Fava both load again.

The plugin then makes each citation a Document entry that Fava serves itself,
under the account it belongs to and carrying `paperless-id`, `paperless-title`
and `paperless-url`, and adds `document-paperless-42: "42.pdf"` to the citing
entry or posting, which Fava shows as a link. `link_documents`, loaded after
it, links each entry and its document both ways and tags the document
`#linked` — which Fava's journal hides by default. Citations on postings open
from Fava 1.31 on.

With the cache in place, a citation it cannot serve is an error that `sync`
mends: an ID the cache does not hold, because it is wrong or was cited since
the last `sync`, or a file gone from the cache. A cache with no index judges
nothing, so the ledger loads clean where Paperless cannot be reached.

**Which account a document is shown under.** A citation on a posting: that
posting's account. On a balance assertion: its account. On a transaction: the
account a balance assertion elsewhere cites the same document for — it is
that account's statement — or else the first income or expense the entry
records, or else its first posting. Cite on the posting to choose. A document
is dated as Paperless dates it, but never before its account opens.

**On the same machine as Paperless**, `'originals': '/path/to/media/documents/originals'`
makes `sync` link to Paperless's own files instead of copying them, after
checking them against Paperless's checksums. Paperless renames a file when its
fields change; until the next `sync`, that citation is an error.

`'version': 'archive'` takes Paperless's searchable PDF instead of the
original as it was given, where Paperless made one.

## Proving what is cited

```sh
beancount-paperless lock  books.beancount        # with 'lock': 'paperless.lock'
beancount-paperless check books.beancount
```

Paperless can add a version to a document — rotating a page does — or put a
new file behind an ID. `lock` records, in the `lock` file committed beside the
ledger, the version each document was cited at and its file's checksum.
`check` proves every document cited or registered still exists, and with a
lock, that it still holds that version and that file, saying which of these it
is when not: a newer version was added, the version cited was deleted, or the
file is different. After looking, `lock --accept 42` records it again. Without
a lock, `check` proves existence only. A lock naming an ID twice, as a merge
that kept both sides would, is refused until one row is chosen.

A lock made before Paperless 3, which recomputed every checksum as SHA-256,
still holds: where the algorithms differ, `check` fetches the file and hashes
it the old way.

Each command refuses a ledger with any error but those known to leave every
entry in place: a failed balance assertion or pad, a validation, a document not
matched to an entry, what Beancount's own checking plugins report, and a cache
behind the ledger, which `sync` mends. Any other may hide what the ledger
cites: a typo can drop its whole entry, citations and all, and a plugin that
did not run may have made entries that cite. So a typo cannot unlock a document
or empty the cache. Each proves the address and the token with one
request before anything else, and says why a document is unavailable: no such
document, one the token may not see, an ID now merged into another document as
one of its versions, or a file Paperless has lost; or, if asking why fails,
that the document was not found and what failed. Each exits 1 if any document
failed, naming it, and 2 if it could not run.

## Configuration

| Key | |
|---|---|
| `url` | Paperless's address. Citations link to it; the command line reaches its API there. |
| `cache` | Where `sync` keeps the documents cited and registered. Turns on copy mode. |
| `originals` | Paperless's originals folder, when on the same machine: link, do not copy. |
| `version` | `original` (the default) or `archive`. |
| `lock` | The file `lock` writes and `check` proves. |
| `token_file` | A file holding a Paperless API token. `BEANCOUNT_PAPERLESS_TOKEN` overrides it. |

Relative paths are taken from the ledger's folder. Write paths with forward
slashes, on Windows too — `'C:/Users/me/paperless'` — since Beancount and then
Python each read a backslash as an escape.

The token is never read from the ledger, never printed, and never written
anywhere, and goes only to `url`: no redirect is followed, and one is named
instead, so `url` can be set to where it leads. A proxy the environment names
(`https_proxy`, `http_proxy`, `no_proxy`) is used, as curl and Python's own
tools use one. Nothing here writes to Paperless.

## Security

Fava has no login of its own. In copy mode, every document the ledger cites or
registers can be downloaded by anyone who can reach Fava, whatever Paperless's
own permissions say. Fava serves only files a Document entry names, so this is
limited to what the ledger cites or registers — but put Fava behind
authentication, or use link mode, if that matters.

The token is only as private as the way to `url`. Over `https://` only
Paperless reads it, and a proxy on the way sees an encrypted tunnel. Over
`http://` anything on the way can read it, a proxy the environment names
included, so use https wherever the network between is not all yours.

## Verify a release

Each release on GitHub carries the sdist and the wheel, the same two files PyPI
has, and their provenance. The [GitHub CLI](https://cli.github.com/), `gh`,
checks a file wherever you got it, signed in (`gh auth login`). Below, the
wheel of a release `v<version>`; the sdist,
`beancount_paperless-<version>.tar.gz`, is checked the same way.

**That the file is one the release published.** GitHub attests each release as
it is published, binding its tag to its commit and each file to its digest, and
the release can change neither after.

```sh
gh release verify-asset v<version> beancount_paperless-<version>-py3-none-any.whl \
  --repo TylerVigario/beancount-paperless
```

A pass prints:

```text
Calculated digest for beancount_paperless-<version>-py3-none-any.whl: sha256:<the file's digest>
Resolved tag v<version> to sha1:<the commit the tag names>
Loaded attestation from GitHub API

✓ Verification succeeded! beancount_paperless-<version>-py3-none-any.whl is present in release v<version>
```

**That the Release workflow built it, run from `main`.** The workflow signs the
build's provenance for each file it publishes. GitHub keeps a copy, and the
release attaches it as `provenance.sigstore.json`.

```sh
gh attestation verify beancount_paperless-<version>-py3-none-any.whl \
  --repo TylerVigario/beancount-paperless \
  --signer-workflow TylerVigario/beancount-paperless/.github/workflows/release.yml \
  --source-ref refs/heads/main
```

In a terminal, a pass ends:

```text
✓ Verification succeeded!

The following 1 attestation matched the policy criteria

- Attestation #1
  - Build repo:..... TylerVigario/beancount-paperless
  - Build workflow:. .github/workflows/release.yml@refs/heads/main
  - Signer repo:.... TylerVigario/beancount-paperless
  - Signer workflow: .github/workflows/release.yml@refs/heads/main
```

Out of a terminal it prints nothing when it passes: its exit status is the
answer, 0 for a pass, and 1, with the reason, for anything else.

The provenance names the commit the workflow ran on, which is the parent of the
commit the tag names. The release builds its files before GitHub records the
release's own commit, which adds only the version and the changelog. PyPI shows
each file's provenance as well, from an attestation the same workflow signs as
it uploads.

**That a rebuild matches.** In a clone of the tag, on Linux on x86_64, with uv
at the version on the `&uv` line of its `.github/workflows/ci.yml`,
`sh .github/build.sh dist` builds both files again, byte for byte. The release
builds on Linux on x86_64, and that is the only system CI rebuilds on. The
script doesn't run on Windows.

## License

GPL-2.0-or-later. A Beancount plugin runs inside Beancount, which is
GPL-2.0-only.
