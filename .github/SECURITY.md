# Security

beancount-paperless runs inside Beancount whenever a ledger loads it. Its
command line holds a Paperless API token and writes files into a folder next to
the ledger. A flaw could leak that token or the documents it can read, or write
files where they don't belong. Please report it privately.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting: [report a
vulnerability](https://github.com/TylerVigario/beancount-paperless/security/advisories/new),
on this repository's Security tab. Only the repository's maintainers see the
report. The fix is worked out there until a release carries it.

Include the beancount-paperless version (`pip show beancount-paperless`, or the
commit), your Beancount, Python and Paperless-ngx versions, and your operating
system. Give the steps, or a ledger that shows the problem. Use an invented
ledger, never a real one, and never send a real token.

Don't open a public issue or pull request for a vulnerability.

You should get a reply within a few days. This project has one maintainer, so a
fix may take longer than a reply, but you will be told what is happening.

## What counts

For example: the token reaching anywhere but the configured `url` and a proxy
the environment names on the way there, or being printed, logged or written to
disk; a file written or removed anywhere except the cache folder and the lock
file; anything written to Paperless; or a ledger or a Paperless response that
makes any of these happen.

Fava has no login of its own, so in copy mode anyone who can reach Fava can
download every document the ledger cites or registers. And over an `http://`
`url`, anything between the command and Paperless can read the token, a proxy
the environment names included. Both are documented in the README's Security
section, and neither is a vulnerability.

## Which versions are fixed

Only the newest release gets fixes, and a fix ships in the next release.

## Where a fix is announced

In a security advisory on this repository, published with the release that
carries the fix, and in that release's notes.
