#!/bin/sh
# version-check.sh — the package's version is the newest release's, or 0.0.0 before the first.
#
#   sh .github/version-check.sh
#
# Run by CI on every pull request and by the Release workflow before it derives a version.
# Only the release writes __version__, and it moves main to the commit that records it only
# once the release is published, so main's is always the newest release tag's. Any other is
# a hand edit, or a release that published and stopped before it moved main. That one fails
# here on every pull request, so nothing merges until a new Release run finishes it, and
# main stays where that run can fast-forward it. Needs the history and the tags
# (fetch-depth: 0).
set -eu
cd "$(dirname "$0")/.."

file=src/beancount_paperless/__init__.py
fail() { echo "version-check: $*" >&2; exit 1; }
semver='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'
[ "$(grep -c '^__version__ = ' "$file")" = 1 ] \
    || fail "$file has no single __version__ line a release can rewrite"
v=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$file")
echo "$v" | grep -qE "$semver" || fail "$file's __version__ is not a version a release can rewrite"
newest=$(git tag --list 'v*' | sed 's/^v//' | { grep -E "$semver" || true; } | sort -V | tail -n 1)
if [ -z "$newest" ]; then
    [ "$v" = 0.0.0 ] \
        || fail "$file says $v, and nothing is released yet: it says 0.0.0 until the first
       release, and only the Release workflow writes it"
    echo "version-check: no release yet; $file says 0.0.0"
    exit 0
fi
if [ "$v" = "$newest" ]; then
    echo "version-check: $file says $v, the newest release"
    exit 0
fi
git merge-base --is-ancestor "v$newest^{commit}" HEAD \
    || fail "v$newest is published and main does not record it: its release stopped before it
       moved main. Run the Release workflow, with auto, to finish it"
fail "$file says $v and the newest release is $newest; only the Release workflow writes the
       version"
