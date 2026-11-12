# beancount-paperless

A Beancount plugin and a small command line tool: a ledger cites documents
kept in Paperless-ngx by ID, `paperless: N`, and the plugin links each one to
Paperless or, from a cache `sync` fills, makes it a document Fava opens.
`README.md` is the user's account of it; the module docstrings are the
mechanism.

It is built from the vts lane, whose `beancount-paperless.md` tracker holds
the decisions behind it and what is still open. Two ledgers run on it as an
editable install, the vts lane's and the finances lane's, so what is in this
working tree is what both load: it never sits broken between commits, and a
change to what a ledger sees is told to the finances lane.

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
- **No remote yet.** Creating the GitHub repository, publishing to PyPI and
  cutting any release are Tyler's. Commit straight to `main`; Conventional
  Commits.

## Working on it

```sh
uv run pytest
uv run ruff check
```
