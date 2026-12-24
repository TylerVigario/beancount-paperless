# Contributing to beancount-paperless

This guide is for changing beancount-paperless. Using it is covered in the README
and in `docs/`.

## Set up

You need [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer. In a clone:

```sh
sh .github/setup.sh
```

This runs `uv sync`, which installs the package in editable mode along with
pytest and ruff. Fava is installed too if your Python is 3.11.5 or newer; the
one test that needs Fava is skipped without it.

It also turns on two git hooks, for every worktree of the clone:

- **pre-push** runs ruff's lint and format checks and the tests before a push,
  with the same commands CI runs.
- **commit-msg** checks each commit message the way CI checks a pull request's
  title, with the same version of [cocogitto](https://docs.cocogitto.io/). The
  setup installs it in the clone's git directory. It is pinned for Linux on
  x86_64. Elsewhere the setup does the rest, then says cocogitto isn't
  installed and exits 1, and the hook tells you each message went unchecked.

The hooks are a convenience, not a gate: CI is, and `--no-verify` skips them.
Run the setup again when cocogitto's version in `.github/setup-cog.sh` changes.

uv won't use any release less than a week old, and it won't build any dependency
from source. Both settings are under `[tool.uv]` in `pyproject.toml`. If you
need a release sooner, for example a security fix, add an
`exclude-newer-package` entry for that one package. Don't turn the wait off.

## Test a change

```sh
uv run pytest
uv run ruff check
uv run ruff format
```

CI checks the code is formatted as `ruff format` leaves it.

CI runs the tests on Python 3.11 to 3.14 on Linux, and on the newest Python on
macOS and Windows. It also tests both ends of what `pyproject.toml` allows: the
oldest Beancount on Python 3.11, and the newest release of everything that is at
least a week old. Each run's header shows which Beancount and Fava it tested.

CI also builds the sdist and the wheel the way a release does, twice, and
fails unless both builds are the same to the byte. It then runs the tests
against the wheel instead of the tree. To build them yourself:

```sh
sh .github/build.sh dist
```

That builds with the hatchling `uv.lock` holds, in the `build` dependency
group, on uv's own build of the Python the script names, which uv downloads
unless you have turned its downloads off. CI and the release build on Linux on
x86_64, so that is where a build is shown to match a release's. The script
doesn't run on Windows, where an environment's Python is in `Scripts`, not
`bin`. `uv build` works too, but with whichever hatchling `[build-system]`
resolves to and whichever Python uv finds, so its files can differ from a
release's: another build of the same Python can compress the same contents
differently.

A fix comes with a test that fails without it. The tests' fake Paperless server
is in `tests/conftest.py`.

If you change the commands a CI job runs, change `.github/hooks/pre-push` to
match in the same pull request.

## What every change keeps

- **Invented data only.** Tests, examples and docs use made-up ledgers, payees
  and documents. Never use a real ledger, a real Paperless address or a real
  document title.
- **Read-only toward Paperless.** Nothing here writes to Paperless. If a
  feature would need to, open an issue first so it can be decided.
- **The token is never printed, logged or written to disk.** A test checks
  this.
- **Errors, never crashes.** A wrong citation is an error on its entry. The
  plugin never raises out of a ledger load.

## Shape a pull request

- **One concern per pull request.** A fix and its test go together. An
  unrelated tidy-up goes in its own pull request.
- **The title is a [Conventional Commit](https://www.conventionalcommits.org/)**:
  a type, then what is true once it lands. Two types mean something to a
  release: `feat` moves the minor version and `fix` the patch. Any other type
  cocogitto knows, such as `docs`, `test`, `ci`, `refactor` or `chore`, is a
  label and moves neither. Pull requests are squash-merged, and the title
  becomes the commit message. A required check, cocogitto's, refuses a title
  that is not a Conventional Commit or whose type it does not know, and runs
  again when you edit it.
- **The description says what changed and how it was tested**, and closes the
  issue it fixes, for example `Closes #12`.
- **When behaviour changes, update the README and `docs/` in the same pull
  request.** The README is the way in: what the package is for, a quick start,
  every setting, and security. `docs/guide.md` holds the detail. PyPI shows the
  README too, so its links and images are full addresses.

## Workflows

Workflows name each action by its release tag. `.github/workflows/actions.lock`
records the commit each tag pointed to, and the repository only runs actions
listed there. If you add or edit a workflow, or a `uses:` line in one, run
[`gh actions-lock`](https://github.com/github/gh-actions-lock) in the same
change. Never edit the lockfile by hand. CI's `gh actions-lock --verify` names
anything missing.

Every job that runs on a pull request is a required check, by its `name:`, and
a pull request must be up to date with `main` to merge. A job added or renamed,
or a matrix changed, changes `.github/rulesets/main.json` in the same pull
request; `.github/rulesets/README.md` says how that is applied.

The uv version is set once, on the `&uv` line in `.github/workflows/ci.yml`,
and the Release workflow reads it from there. It must be a version setup-uv
has a checksum for, or every job fails.

## Dependencies

Dependabot proposes updates to uv packages and to actions once a month, once
they are at least a week old, or two weeks for a new major version of a uv
package. It updates every package in `uv.lock`, not only those
`pyproject.toml` names, and brings the minor and patch updates in one pull
request. To change a dependency yourself, edit
`pyproject.toml` and run `uv lock`. Never edit `uv.lock` by hand.

Four tools CI installs are pinned by hand, where Dependabot can't see them:
uv on the `&uv` line in `.github/workflows/ci.yml`, cocogitto in
`.github/setup-cog.sh`, gh-actions-lock in `ci.yml`'s lockfile job, and the
Python `.github/build.sh` builds with. Each week the Pins workflow opens an
issue for each of the first three that is behind its newest release a week
old, and closes it once the pin catches up. `sh .github/pins.sh` prints the
same comparison. The Python is uv's own build of it, and each uv offers a
fixed list of those, so it moves only with uv: CI's build job fails until
`PYTHON` names the newest of its line that the pinned uv offers.

Any known vulnerability in a locked package fails a required check, whatever
its severity. Run the same audit with `uv run --no-project .github/audit.py`.
Fix it by moving to a fixed release. If the affected code isn't reached here,
it can instead be set aside in `.github/audit.toml`, with the reason and a date
no more than three months out; that file says how.

## Releases

The maintainer releases, by running the Release workflow from `main`; a dry run
writes nothing. It derives the version from the Conventional Commit types
merged since the last release, runs CI, builds the sdist and the wheel with
`.github/build.sh`, signs their provenance, publishes them as a GitHub release
and on PyPI, and then records the version and `CHANGELOG.md` on `main`, in a
commit of its own. The top of `.github/workflows/release.yml` says how, and
what it does when a run stops part way.

Nothing else writes the version: `__version__` in
`src/beancount_paperless/__init__.py` is the newest release's, `0.0.0` before
the first, and a required check fails a pull request that changes it. Don't
edit `CHANGELOG.md` either; the release writes it.
