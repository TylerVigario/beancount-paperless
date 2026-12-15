#!/bin/sh
# write-changelog.sh — regenerate CHANGELOG.md at a release and print the new release's
# notes.
#
# Run by the release workflow, in the dry run's preview and again when it builds, in the
# runner's clone:
#
#   sh .github/write-changelog.sh <tag> [CHANGELOG.md] > notes.md
#
# Between the FIRST and the LAST `- - -` line the file is cog's full `cog changelog`,
# rewritten at every release. The preamble above the first separator and everything from
# the last one on are kept verbatim. Below the last is the first release, "Initial
# release.": a first release has no earlier version to differ from, but cog renders it as
# every commit since the repository began (cocogitto/cocogitto#580). So the first release
# writes that section itself, below the last separator, and later ones drop cog's section
# for it.
#
# THE DATE. cog names a section only after a tag, and dates it by the commit the tag is on.
# The release's tag does not exist yet, and set on HEAD — the last change merged — it would
# date the release by that merge instead (cocogitto/cocogitto#579). So the tag goes on an
# empty commit made now; the forge's release commit follows within minutes. The commit and
# the tag exist in this clone only and are gone before this exits; CHANGELOG.md keeps the
# result.
#
# The release notes, on stdout, are the new version's section without the separator cog
# closes it with.
#
# The same method as press's .github/write-changelog.sh, which it came from. Both go when
# #580 is fixed.
set -eu

tag=${1:?usage: write-changelog.sh <tag> [CHANGELOG.md]}
path=${2:-CHANGELOG.md}
semver='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'
version=${tag#v}
echo "$version" | grep -qE "$semver" && [ "$tag" = "v$version" ] \
    || { echo "write-changelog: $tag is not a v tag of a version" >&2; exit 1; }

# The release's tag does not exist yet when this runs. One the clone holds already is a release's
# own, and is not this script's to move or delete.
if git rev-parse -q --verify "refs/tags/$tag" >/dev/null; then
    echo "write-changelog: $tag is a tag in this clone already; this writes the changelog for a" >&2
    echo "                 release not yet tagged" >&2
    exit 1
fi

out=$(mktemp)

# The first release: no version tag yet. It is the section below the last separator, and
# nothing goes between the two.
if [ -z "$(git tag --list 'v*' | sed 's/^v//' | { grep -E "$semver" || true; })" ]; then
    trap 'rm -f "$out"' EXIT
    awk -v path="$path" -v v="$version" '
        function fail(msg) { print "write-changelog: " msg > "/dev/stderr"; exit 1 }
        { line[++n] = $0; if ($0 == "- - -") { if (!first) first = n; last = n } }
        END {
            if (!first || first == last)
                fail(path " needs a \"- - -\" line under its preamble and another under that")
            for (i = first + 1; i <= n; i++)
                if (i != last && line[i] != "")
                    fail(path " has something below its preamble, and no release is tagged yet")
            for (i = 1; i <= last; i++) print line[i]
            print ""
            print "## " v
            print ""
            print "Initial release."
        }
    ' "$path" > "$out"
    cp "$out" "$path"
    echo "wrote $path" >&2
    echo "Initial release."
    exit 0
fi

gen=$(mktemp)
made=
tagged=
# Undo what was made even when a step fails half-way, so the clone is left as it was found: the
# tag only once this made it, never one the clone held already.
cleanup() {
    rm -f "$gen" "$out"
    if [ -n "$tagged" ]; then git tag -d "$tag" >/dev/null 2>&1 || true; fi
    if [ "$made" = commit ]; then git reset -q --soft HEAD~1; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Signing is off for both: they are never pushed, and a machine that signs by default would
# otherwise stop here asking for a tag message.
git -c user.name=beancount-paperless-release -c user.email=noreply@github.com \
    -c commit.gpgSign=false \
    commit -q --allow-empty --no-verify -m "release: $tag (local, never pushed)"
made=commit
git -c tag.gpgSign=false tag "$tag"
tagged=yes
cog changelog > "$gen"

awk -v gen="$gen" -v path="$path" '
    function fail(msg) { print "write-changelog: " msg > "/dev/stderr"; exit 1 }
    { line[++n] = $0; if ($0 == "- - -") { if (!first) first = n; last = n } }
    END {
        if (!first || first == last)
            fail(path " needs a \"- - -\" line under its preamble and one above the first release")
        for (i = last; i <= n; i++)
            if (line[i] ~ /^## [0-9]+\.[0-9]+\.[0-9]+[ \t]*$/) { v = substr(line[i], 4); sub(/[ \t]+$/, "", v); break }
        if (v == "") fail("no \"## X.Y.Z\" heading below the last separator of " path)

        # cog sections, up to the one for the first release.
        while ((getline g < gen) > 0) {
            if (index(g, "## [v" v "]") == 1) { found = 1; break }
            kept[++k] = g
        }
        if (!found) fail("cog changelog has no section for v" v "; is the history complete?")
        # Drop the separator and blank lines cog leaves ahead of the section that was cut.
        while (k > 0 && (kept[k] == "" || kept[k] == "- - -")) k--
        if (k == 0) fail("cog changelog produced no releases after v" v "; refusing to write the changelog")

        for (i = 1; i <= first; i++) print line[i]
        for (i = 1; i <= k; i++) print kept[i]
        print ""
        for (i = last; i <= n; i++) print line[i]
    }
' "$path" > "$out"
cp "$out" "$path"
echo "wrote $path" >&2

awk '/^## /{n++} n==1 { line[++k] = $0 }
     END { while (k > 0 && (line[k] == "" || line[k] == "- - -")) k--
           for (i = 1; i <= k; i++) print line[i] }' "$gen"
