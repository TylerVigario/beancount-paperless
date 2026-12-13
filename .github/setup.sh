#!/bin/sh
# Set a clone up for working on beancount-paperless. Run it once in a clone,
# and again when cocogitto's pin in .github/setup-cog.sh moves.
#
#   sh .github/setup.sh
#
# Syncs the environment the checks run in, and points git at .github/hooks for
# every worktree of the clone. The hooks are tracked, so a worktree added later
# has them. The commit-msg hook needs cocogitto at the version CI uses, which
# this installs in ci-tools/ in the clone's git directory, shared by every
# worktree and never tracked.
#
# The hooks are not a gate; CI's checks are, and --no-verify skips the hooks.
# cocogitto is pinned for Linux on x86_64, as CI runs. On any other system this
# says so and fails with the hooks in place, and the commit-msg hook says each
# message went unchecked.
set -eu
cd "$(dirname "$0")/.."

uv sync --locked

common=$(cd "$(git rev-parse --git-common-dir)" && pwd)

# A hook of your own stops running once git looks here instead: say which.
before=$(git config --type=path core.hooksPath || true)
git config --local core.hooksPath .github/hooks
case $before in
    .github/hooks) ;;
    *) own=$(find "${before:-$common/hooks}" -type f ! -name '*.sample' 2>/dev/null \
                 | sed 's|.*/||' | sort | paste -s -d ' ' -)
       [ -z "$own" ] || echo "setup: git ran the hooks in ${before:-$common/hooks}, and now" \
                             "runs .github/hooks instead of these: $own" ;;
esac
echo "setup: git runs the hooks in .github/hooks"

sh .github/setup-cog.sh "$common/ci-tools" \
    || { echo "setup: cocogitto is not installed, so the commit-msg hook checks nothing" >&2
         exit 1; }
