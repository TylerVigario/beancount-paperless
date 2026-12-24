# beancount-paperless

A Beancount plugin and a small command line tool: a ledger cites documents
kept in Paperless-ngx by ID, `paperless: N`, and the plugin links each one to
Paperless or, from a cache `sync` fills, makes it a document Fava opens.
`README.md` and `docs/` are the user's account of it; the module docstrings
are the mechanism. PyPI shows the README too, so its links and images are
full addresses.

## Rules

- **Invented data only.** Tests, examples and docs use made-up ledgers,
  payees and documents. Nothing drawn from a real ledger or a real Paperless
  instance goes in a commit — no real payee, amount, ID, title or address.
- **Read-only toward Paperless.** Nothing here writes to Paperless. A feature
  that would must be decided first, not slipped in.
- **The token is never printed, logged or written.** A test proves it.
- **Errors, never crashes.** A wrong citation is an error on its entry; the
  plugin never raises out of a ledger load.
- **GPL-2.0-or-later**, because a plugin runs inside Beancount, which is
  GPL-2.0-only. Do not change it.
- **Changes arrive by pull request.** `main` takes a squash merge only, and
  the pull request's title is its commit: a Conventional Commit. Releases,
  and publishing to PyPI, are the maintainer's.

## Working on it

```sh
sh .github/setup.sh   # once per clone: the environment and the git hooks
uv run pytest
uv run ruff check
uv run ruff format
```

`.github/CONTRIBUTING.md` tells a contributor how to set up, test and shape a
change. A change to any of those updates it in the same pull request.
