# Rulesets

`main.json` and `main-history.json` protect `main`. They are committed because
a ruleset is state that lives only on GitHub. It is gone when the repository is
recreated or forked, and nothing in a clone shows it. Each file is the source
of truth, and what GitHub holds is a copy of it.

Apply a file; never configure a ruleset by hand. Change a ruleset in place,
never by deleting it and making it again. GitHub keeps 180 days of each
ruleset's history, and that history belongs to the ruleset, so a recreated one
starts over:

```sh
# the first time
gh api repos/TylerVigario/beancount-paperless/rulesets --method POST --input .github/rulesets/main.json

# every time after
gh api repos/TylerVigario/beancount-paperless/rulesets --jq '.[] | [.id, .name]'
gh api repos/TylerVigario/beancount-paperless/rulesets/<id> --method PUT --input .github/rulesets/main.json
```

Every parameter of every rule is written, including those left at their
defaults. GitHub fills in a parameter a payload leaves out, and it has added
parameters to rules already applied, so a payload that names only what it
changes stops describing the state it claims to be the source of. Read the
applied ruleset back whole and compare it with the file:

```sh
gh api repos/TylerVigario/beancount-paperless/rulesets/<id>
gh api repos/TylerVigario/beancount-paperless/rules/branches/main
```

Never use the legacy branch-protection API. It reports no protection where a
ruleset is plainly active.

A read-back shows the configuration, not that it works. A rule is proven by an
attempt: push a scratch commit straight to `main`, and the push is refused.

## main.json

**A pull request is the only way in.** Nobody pushes to `main`, and no bot
does either.

**No approving review is required.** One person maintains this repository and
cannot approve their own pull request, so requiring a review would block every
change. The count is zero for that reason alone. Nothing that is not a person
fills it: GitHub's setting that lets Copilot's approval count toward merge
requirements stays off, and the workflows' token cannot approve a pull request.

**Squash only.** The pull request's title becomes the commit, so the title is
the one string a convention has to hold. A merge commit adds a second parent
to a history that stays linear anyway. A rebase replays the branch's commits as
they are, and nothing that checked the title has seen them.

**Code scanning stops a merge.** CodeQL's findings on a pull request are a
rule enforced at merge, not alerts someone may leave open. The security
threshold is medium: CodeQL rates a script injection in a workflow run by a
pull request or a push as medium, so a threshold of high would merge one, and
CodeQL's own check passes with it open. Any other finding stops a merge at
error.

**Every job must pass.** `required_status_checks` requires each job that
runs on a pull request, by its `name:`, so a red check names what failed:

- `Validate PR title`: the title, which becomes the commit, is a
  Conventional Commit.
- `The code passes ruff check`, `The code is formatted as ruff formats it`,
  and the tests on each Python, on macOS and Windows, and with the oldest and
  the newest dependencies.
- `Every workflow and each action it runs are in actions.lock`.
- `The sdist and wheel build as a release builds them, the same each time`,
  and `The tests pass against the wheel a release would publish`.
- `The package's version is the one the last release wrote`: only the Release
  workflow writes `__version__`, and while a release is left half-done every
  pull request fails it until a Release run finishes that release.
- `Every known vulnerability in uv.lock is fixed or set aside`: any advisory
  against a locked package fails it, whatever its severity, unless
  `.github/audit.toml` sets it aside with a reason and a date.
- `Analyze actions` and `Analyze python`: CodeQL's analysis of the workflows
  and of the Python finished. What it found is the `code_scanning` rule's.

A matrix job's name carries a short label for its matrix value, never a
runner image, which moves. Each combination is a context of its own, so
adding a job, renaming one or changing a matrix means changing this file with
it: relax the rule, merge the change, tighten it again, and read the applied
ruleset back. A context that names no job holds every pull request until it
is fixed; a job that no context names gates nothing.

`Lint main`, the check of what lands, is not required and must never be: it
runs only on a push to `main`, so a pull request would wait for it forever.
The Pins workflow's job is not required either: it runs weekly and by hand,
never on a pull request.

**`strict_required_status_checks_policy: true`.** A pull request merges only
once its checks have passed against the `main` it lands on. Two pull requests
can each pass against an older `main` and fail together, so one that has
fallen behind takes in the new commits and passes again first.

`require_extra_approval_for_unattributed_changes` is written as `true`, the
value GitHub holds on the maintainer's other repositories. GitHub's REST
reference does not document it.

## main-history.json

**`deletion` and `non_fast_forward`.** No push may delete `main` or rewrite it.

**`required_linear_history`.** Turning off merge commits in the settings is
not the same lever. A setting comes back on with one call, and settings keep no
history of the kind a ruleset does. This rule holds the shape if the setting
drifts.

**A ruleset of its own, exempting nobody.** An exemption reaches every rule in
the ruleset that lists it. Kept apart, these three hold even against whatever
`main.json` may one day exempt.
