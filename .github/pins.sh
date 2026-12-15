#!/bin/sh
# Compare each tool CI installs at a version pinned by hand with its newest
# release a week old.
#
#   sh .github/pins.sh            print the comparison
#   sh .github/pins.sh --issues   and keep an issue open for each release a pin is behind
#
# The Pins workflow runs it weekly with --issues. Run without it, it changes
# nothing.
#
# These are the pins Dependabot can't see: a version set in a shell script, a
# YAML anchor or an env: block declares no dependency for it to match. They
# stay pinned; this only says when upstream has moved. A tool pinned by hand
# anywhere else needs a line at the bottom, unless another pin decides it: the
# Python .github/build.sh names is uv's own build, from a list the uv pinned
# here fixes, and CI's build job checks it against that list.
#
# A release counts once it is a week old, as Dependabot and uv wait a week
# before taking one: a poisoned release is usually found and pulled within
# days. The newest of those by version, not by date, so a fix to an older line
# published since isn't taken for the newest. Drafts and prereleases aren't
# releases.
#
# Needs gh, authenticated (GH_TOKEN in a workflow), and jq. A pin it can't read,
# or a release it can't fetch, fails the run: a tool left out would read as
# one that is current.
set -eu
cd "$(dirname "$0")/.."

issues=false
case ${1:-} in
    --issues) issues=true ;;
    "") ;;
    *) echo "usage: sh .github/pins.sh [--issues]" >&2; exit 2 ;;
esac

fail() { echo "pins: $*" >&2; exit 1; }

# Digits and dots, starting with a digit. Anything else, including the two
# lines of a pattern that matched twice, isn't a version this can compare.
version() {
    case $1 in
        [0-9]*) case $1 in *[!0-9.]*) return 1 ;; esac ;;
        *) return 1 ;;
    esac
}

# The title names the release, so an issue closed by hand stays closed until a
# later release opens the next one.
suffix=" is released, and CI still pins an earlier version"
if $issues; then
    all=$(gh issue list --state all --limit 1000 --json number,title,state,body)
fi

report() {
    title="$tool $latest$suffix"
    # This tool's issues, whichever release they name.
    mine=$(printf '%s' "$all" | jq -c --arg p "$tool " --arg s "$suffix" '[.[]
        | select((.title | startswith($p)) and (.title | endswith($s)))
        | select(.title | ltrimstr($p) | rtrimstr($s) | test("^[0-9][0-9.]*$"))]')

    if [ "$state" = current ]; then
        for n in $(printf '%s' "$mine" | jq -r '.[] | select(.state == "OPEN") | .number'); do
            gh issue close "$n" \
                --comment "CI now pins $tool $pinned, as new as its newest release a week old."
            echo "  closed #$n"
        done
        return 0
    fi

    # shellcheck disable=SC2016 # the backticks are Markdown, not a command
    body=$(printf 'CI installs %s %s, pinned in `%s`. %s %s:\n%s\n\n%s\n%s\n' \
        "$tool" "$pinned" "$file" "Its newest release a week old is" "$latest" "$url" \
        "Dependabot can't see this pin, so nothing else reports it. Opened by the Pins" \
        "workflow, which keeps these numbers current and closes this once the pin catches up.")
    same=$(printf '%s' "$mine" | jq -c --arg t "$title" '[.[] | select(.title == $t)][0] // empty')
    if [ -z "$same" ]; then
        n=$(gh issue create --title "$title" --body "$body")
        n=${n##*/}
        echo "  opened #$n"
    else
        n=$(printf '%s' "$same" | jq -r .number)
        if [ "$(printf '%s' "$same" | jq -r .state)" = OPEN ] \
                && [ "$(printf '%s' "$same" | jq -r .body)" != "$body" ]; then
            gh issue edit "$n" --body "$body" > /dev/null
            echo "  updated #$n"
        fi
    fi
    # An open issue for an earlier release is answered by this one.
    for old in $(printf '%s' "$mine" \
            | jq -r --arg t "$title" '.[] | select(.state == "OPEN" and .title != $t) | .number'); do
        gh issue close "$old" --comment "Superseded by #$n."
        echo "  closed #$old"
    done
}

# check <tool> <file> <sed program printing its pin> <owner/repo on GitHub>
check() {
    tool=$1 file=$2
    pinned=$(sed -n "$3" "$file")
    version "$pinned" || fail "cannot read one $tool version from $file"
    r=$(gh api "repos/$4/releases?per_page=100" --jq '.[]
        | select((.draft or .prerelease) | not)
        | select((.published_at | fromdateiso8601) <= now - 7 * 86400)
        | select(.tag_name | test("^v?[0-9][0-9.]*$"))
        | (.tag_name | ltrimstr("v")) + " " + .html_url' | sort -V | tail -n 1)
    latest=${r%% *} url=${r#* }
    version "$latest" || fail "cannot read the newest $tool release a week old"
    if [ "$(printf '%s\n%s\n' "$pinned" "$latest" | sort -V | tail -n 1)" = "$pinned" ]; then
        state=current
    else
        state=behind
    fi
    printf '%-16s %-9s %-9s %s\n' "$tool" "$pinned" "$latest" "$state"
    if $issues; then report; fi
}

printf '%-16s %-9s %s\n' tool pinned week-old
check uv .github/workflows/ci.yml \
    's/^ *version: &uv "\([^"]*\)"$/\1/p' astral-sh/uv
check cocogitto .github/setup-cog.sh 's/^COG_VERSION=//p' cocogitto/cocogitto
check gh-actions-lock .github/workflows/ci.yml \
    's/^ *ACTIONS_LOCK_VERSION: *"\([^"]*\)"$/\1/p' github/gh-actions-lock
