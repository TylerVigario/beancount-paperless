"""Cite documents kept in Paperless-ngx from a Beancount ledger, by document ID.

    plugin "beancount_paperless" "{'url': 'https://paperless.example.com'}"

An entry cites a document as `paperless: 42`. The plugin turns each citation
into a link to the document in Paperless, and, with a cache that
`beancount-paperless sync` fills, into a document Fava opens itself. See
README.md and docs/guide.md for the whole of it.
"""

from beancount_paperless.plugin import paperless

__all__ = ["paperless"]
__plugins__ = ["paperless"]
__version__ = "0.1.1"
