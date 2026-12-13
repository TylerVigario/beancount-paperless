#!/bin/sh
# Install cocogitto, the Conventional Commits checker.
#
#   sh .github/setup-cog.sh          in a job: into /usr/local/bin, with a git identity
#   sh .github/setup-cog.sh <dir>    in a clone: into <dir>/cocogitto-<version>/, nothing else
#
# One file, so the version and its digest are pinned in one place for CI and
# for the commit-msg hook. Dependabot doesn't see this pin, so the Pins
# workflow reports a newer release. A bump edits both lines below.
set -eu

# Pinned by digest as well as version: a release's file can be replaced under
# the same tag, and this runs on every pull request.
COG_VERSION=7.0.0
COG_SHA256=e03938ff2c4c86d71c00c0f3284dbbe95c5ca76fe34a51f33e945c23010d59bb

into=${1:-}

# The build pinned is the one for Linux on x86_64, which CI runs on.
case $(uname -s)/$(uname -m) in
    Linux/x86_64) ;;
    *) echo "setup-cog: cocogitto is pinned for Linux on x86_64, and this is" \
            "$(uname -s) on $(uname -m)" >&2
       exit 1 ;;
esac
target=x86_64-unknown-linux-musl
url="https://github.com/cocogitto/cocogitto/releases/download/${COG_VERSION}/cocogitto-${COG_VERSION}-${target}.tar.gz"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT INT TERM

curl -fsSL --retry 3 -o "$tmp/cog.tar.gz" "$url"
# Checked before it is unpacked, so an archive that fails never chooses where
# its files go.
echo "${COG_SHA256}  ${tmp}/cog.tar.gz" | sha256sum -c -
tar -xzf "$tmp/cog.tar.gz" -C "$tmp"

if [ -n "$into" ]; then
    mkdir -p "$into/cocogitto-$COG_VERSION"
    install -m 0755 "$tmp/${target}/cog" "$into/cocogitto-$COG_VERSION/cog"
    "$into/cocogitto-$COG_VERSION/cog" --version
    exit 0
fi

sudo install -m 0755 "$tmp/${target}/cog" /usr/local/bin/cog
cog --version

# `cog verify` aborts without a git identity, and a fresh runner has none.
# Nothing here commits; cog only prints the author beside the message.
git config --local user.name github-actions
git config --local user.email 'github-actions[bot]@users.noreply.github.com'
