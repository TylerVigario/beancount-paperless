#!/bin/sh
# Build the sdist and the wheel a release publishes, into the directory given:
#
#   sh .github/build.sh OUT_DIR
#
# Built again from a release's tag, they come out byte for byte as published,
# but only by the toolchain that built them, so the tree names each part of it
# exactly:
#
#   uv         the `&uv` line in .github/workflows/ci.yml
#   Python     PYTHON below, uv's own build of it, the newest of its line
#              that uv offers, which CI checks: the same version built
#              elsewhere compresses the same files differently
#   hatchling  uv.lock's build group, with what it needs, by hash
#
# Nothing is taken from the moment or the machine. SOURCE_DATE_EPOCH is unset,
# so hatchling dates every file the same fixed day whenever it runs.
#
# CI builds this way on every pull request, and the Release workflow builds a release
# this way.

set -eu

# The newest 3.14 the uv on ci.yml's &uv line offers. CI's build job fails
# once a uv bump offers a newer one, until this moves with it.
PYTHON=3.14.10

out=${1:?usage: sh .github/build.sh OUT_DIR}
# A new directory or an empty one, so it holds this build and nothing older.
if [ -e "$out" ] && [ -n "$(ls -A "$out")" ]; then
    echo "$out is not empty" >&2
    exit 2
fi
unset SOURCE_DATE_EPOCH

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# The build group alone, in an environment of its own, so the project's is
# left as it was.
UV_PROJECT_ENVIRONMENT="$work/env" uv sync --locked --only-group build \
    --no-install-project --managed-python --python "$PYTHON"

# uv doesn't check what a build without isolation is given against
# `[build-system]`, so this does: the sdist promises others that range.
"$work/env/bin/python" - <<'PY'
import importlib.metadata
import tomllib

from packaging.requirements import Requirement

with open("pyproject.toml", "rb") as f:
    requires = tomllib.load(f)["build-system"]["requires"]
for requirement in map(Requirement, requires):
    if requirement.marker and not requirement.marker.evaluate():
        continue
    try:
        installed = importlib.metadata.version(requirement.name)
    except importlib.metadata.PackageNotFoundError:
        raise SystemExit(f"uv.lock's build group has no {requirement.name}") from None
    if not requirement.specifier.contains(installed, prereleases=True):
        raise SystemExit(
            f"uv.lock's build group has {requirement.name} {installed}, "
            f"outside [build-system]'s {requirement}"
        )
    print(f"{requirement.name} {installed}")
PY

# The sdist from the tree, then the wheel from the sdist, with what was just
# installed rather than what a range resolves to today.
uv build --no-build-isolation --python "$work/env/bin/python" \
    --out-dir "$out" --no-create-gitignore
