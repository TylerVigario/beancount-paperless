# beancount-paperless

[![CI](https://github.com/TylerVigario/beancount-paperless/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/TylerVigario/beancount-paperless/actions/workflows/ci.yml?query=branch%3Amain)
[![PyPI version](https://img.shields.io/pypi/v/beancount-paperless)](https://pypi.org/project/beancount-paperless/)
[![Python versions](https://img.shields.io/pypi/pyversions/beancount-paperless)](https://pypi.org/project/beancount-paperless/)
[![License](https://img.shields.io/pypi/l/beancount-paperless)](https://github.com/TylerVigario/beancount-paperless/blob/main/LICENSE)

**Cite the documents you keep in [Paperless-ngx](https://docs.paperless-ngx.com/)
from your [Beancount](https://beancount.github.io/) ledger, and open them from
[Fava](https://beancount.github.io/fava/).**

Put a document's Paperless ID on the entry it belongs to:

```beancount
2026-03-07 * "Hardware store" "Cable and connectors"
  paperless: 42
  Expenses:Materials        64.98 USD
  Liabilities:Card
```

Fava then links the entry to its receipt:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/TylerVigario/beancount-paperless/main/docs/images/fava-journal-dark.png">
  <img alt="Fava's journal. Under each entry are its Paperless ID, a link to the document in Paperless, and a link to a PDF." src="https://raw.githubusercontent.com/TylerVigario/beancount-paperless/main/docs/images/fava-journal-light.png">
</picture>

*Fava's journal in copy mode, with metadata and postings shown.
`paperless-url` opens the document in Paperless, and `42.pdf` opens a copy
that Fava serves.*

## Why

- **Citations that don't break.** A citation is the document's ID, never a
  path. Paperless renames and re-files a document whenever its fields change,
  and its ID stays the same.
- **Nothing is fetched while the ledger loads.** It loads the same with
  Paperless switched off.
- **Documents inside Fava, if you want them.** Keep a copy of what the ledger
  cites, and Fava shows it as its own.
- **Proof that a document hasn't changed.** Record each cited document's
  version and checksum, and check them whenever you like.
- **A place for documents with no entry.** Register one with the reason, so
  every document is either cited or explained.
- **Read-only.** Nothing here writes to Paperless.

## Install

```sh
pip install beancount-paperless
```

Install it in the same environment as Fava and any other plugin your ledger
loads. It needs Beancount 3 and Python 3.11 or later. It is written against
Paperless-ngx 3, and handles Paperless-ngx 2 too.

## Quick start

1. Add the plugin to your top-level ledger file, with your Paperless address.
   Beancount ignores plugin lines in included files.

   ```beancount
   plugin "beancount_paperless" "{'url': 'https://paperless.example.com'}"
   ```

2. Cite a document by its ID, the number after `/documents/` in its address in
   Paperless: `paperless: 42`.

3. Open the ledger in Fava. The entry's metadata now has a link to the
   document; turn on **Metadata** in the journal to see it.

That is link mode. To open documents inside Fava as well, use
[copy mode](#link-mode-and-copy-mode).

## Citing documents

| To cite | Write |
|---|---|
| a document | `paperless: 42` on the entry |
| more than one | `paperless-2: 43`, `paperless-3: 44`, and so on |
| a document that belongs to one posting | `paperless: 42` on that posting |
| a document no entry can carry | `2026-03-13 custom "paperless-uncited" 43 Liabilities:Card "why"` |

A wrong citation is an error on its entry, and never stops the ledger loading.
[Citing](https://github.com/TylerVigario/beancount-paperless/blob/main/docs/guide.md#citing)
in the guide has every rule.

## Link mode and copy mode

| | Link mode, the default | Copy mode |
|---|---|---|
| **Set** | `url` | `url` and `cache` |
| **A citation opens** | the document's page in Paperless | that page, or a copy inside Fava |
| **Who can open it** | whoever Paperless lets in | anyone who can reach Fava |
| **To keep it current** | nothing to do | run `beancount-paperless sync` |

To turn copy mode on, add a `cache`, a folder of its own, and load Fava's
`link_documents` after the plugin:

```beancount
plugin "beancount_paperless" "{'url': 'https://paperless.example.com',
                               'cache': '.paperless'}"
plugin "fava.plugins.link_documents"
```

Then fill the cache, with an API token from Paperless:

```sh
export BEANCOUNT_PAPERLESS_TOKEN=...
beancount-paperless sync books.beancount
```

Read [Security](#security) first if anyone else can reach your Fava. The guide
covers [copy mode](https://github.com/TylerVigario/beancount-paperless/blob/main/docs/guide.md#copy-mode)
in full.

## Commands

| Command | What it does |
|---|---|
| `beancount-paperless sync <ledger>` | Copies the documents the ledger cites or registers into the cache, and removes those it has let go of. |
| `beancount-paperless lock <ledger>` | Records each one's version and checksum in the `lock` file. |
| `beancount-paperless check <ledger>` | Proves Paperless still has each one and its file and, with a lock, that its version and checksum are the ones recorded. |

Each needs the token, and exits 0 if all is well, 1 if any document failed, and
2 if it could not run or could not finish. The guide says
[what `lock` and `check` prove](https://github.com/TylerVigario/beancount-paperless/blob/main/docs/guide.md#proving-what-is-cited).

## Configuration

Everything is set on the `plugin` line, for the plugin and the commands alike.
It needs a `url` or a `cache`; the commands need the `url`.

| Key | |
|---|---|
| `url` | Paperless's address, with the subpath if it is served under one. Citations link to it, and the commands reach its API there. |
| `cache` | The folder where `sync` keeps the documents cited and registered. Turns on copy mode. |
| `originals` | Paperless's originals folder, when it is on the same machine: `sync` links to the files there instead of copying them. |
| `version` | `original`, the file as it was given to Paperless (the default), or `archive`, Paperless's searchable PDF. |
| `lock` | The file `lock` writes and `check` proves. |
| `token_file` | A file holding a Paperless API token. `BEANCOUNT_PAPERLESS_TOKEN` overrides it. |

Relative paths are taken from the ledger's folder. An encrypted ledger needs full
paths, since Beancount doesn't tell a plugin where one is. Write paths with
forward slashes, on Windows too (`'C:/Users/me/paperless'`), since Beancount and
then Python each read a backslash as an escape.

## Security

**Copy mode opens documents to anyone who can reach Fava.** Fava has no login
of its own, so every document the ledger cites or registers can be downloaded
there, whatever Paperless's own permissions say. Fava serves only files a
Document entry names, so it is limited to those. If that matters, put Fava
behind authentication, or use link mode.

**The token goes only to `url`.** It is never read from the ledger, never
printed and never written anywhere. No redirect is followed: one is named
instead, so `url` can be set to where it leads. A proxy the environment names
(`https_proxy`, `http_proxy`, `no_proxy`) is used, as curl and Python's own
tools use one.

**Use https wherever the network between is not all yours.** Over `https://`
only Paperless reads the token, and a proxy on the way sees an encrypted tunnel.
Over `http://` anything on the way can read it, a proxy the environment names
included.

To report a vulnerability, see the
[security policy](https://github.com/TylerVigario/beancount-paperless/blob/main/.github/SECURITY.md).

## Documentation

- [Guide](https://github.com/TylerVigario/beancount-paperless/blob/main/docs/guide.md):
  every rule for citing, copy mode, and proving what is cited.
- [Verify a release](https://github.com/TylerVigario/beancount-paperless/blob/main/docs/verify-a-release.md):
  check that a file is one a release published, and where it was built.
- [Changelog](https://github.com/TylerVigario/beancount-paperless/blob/main/CHANGELOG.md):
  what changed in each release.

## Contributing

[Report a problem or suggest something](https://github.com/TylerVigario/beancount-paperless/issues/new/choose),
or read the
[contributing guide](https://github.com/TylerVigario/beancount-paperless/blob/main/.github/CONTRIBUTING.md)
to change it yourself.

## License

[GPL-2.0-or-later](https://github.com/TylerVigario/beancount-paperless/blob/main/LICENSE).
A Beancount plugin runs inside Beancount, which is GPL-2.0-only.
