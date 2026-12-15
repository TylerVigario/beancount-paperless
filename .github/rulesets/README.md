# Rulesets

`main.json` and `main-history.json` protect `main`, and `tag.json` and
`version-tag.json` protect tags. They are committed because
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

**A pull request is the only way in, but for a release's own commit.** Nobody
pushes to `main`. Recording a release writes `main`, which no pull request
does, so the Release workflow needs one exemption: `bypass_actors` names the
release App, `beancount-paperless-release` (App ID 6225812), and nothing else.
It is an App installed on this repository alone, never a role: an exemption by
role reaches everything acting in it, and on a repository with one owner,
"repository admin" is the owner and every automation acting for them, which is
everyone the rule is for. Only the Release workflow's publish job can act as
the App, because its key is a secret of the `release` environment, which only
a job running on `main` can read.

An exemption reaches the whole ruleset, so this one holds only what a release
commit cannot pass: it arrives through no pull request, so nothing checks or
scans it. What no write may do to `main`, delete it, rewrite it or merge into
it, is `main-history.json`'s, which exempts nobody, and the App's permissions,
Contents alone, keep it out of `.github/workflows/`. Someone who must push
directly sets `enforcement` to `disabled` first, a deliberate act with a
record.

GitHub refuses an exemption it cannot resolve, and the whole update with it,
so this one can go on only once the App is installed here.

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
the ruleset that lists it. Kept apart, these three hold against the release
App that `main.json` exempts. A release adds one commit to `main` by
fast-forward and removes none, so it passes all three as a merge does.

## tag.json

A tag here names a release, and a release is one sdist and one wheel, on GitHub
and on PyPI, with its version in `__version__`. One version must never name two
sets of files, so a tag is create-once. This goes on before the first tag,
`v0.1.0`: a rule over a namespace already written to has arrived late.

**`deletion`, `non_fast_forward` and `update`.** The first two read as complete
and are not. They stop a tag being removed or moved backward, but moving a tag
to a descendant is a fast-forward, so the rule meant to catch a rewrite says
nothing while the name comes to cover different files. `update` refuses any
move of a tag that exists, and still lets a new one be made.

**`~ALL`, not `refs/tags/v*`.** No tag here should move, whatever its name.

**No `creation` rule, exempting nobody.** Nobody may change a tag, the release
App included. An exemption reaches the whole ruleset, so one past `creation`
here would be past `update` and `deletion` too. Making a tag is open here, so
the release, whose App makes its tag as it publishes, needs no exemption; who
may make a version's tag is `version-tag.json`'s.

Read both tag rulesets back by id, since the rules endpoint answers for
branches only:

```sh
gh api repos/TylerVigario/beancount-paperless/rulesets --jq '.[] | select(.target == "tag") | [.id, .name]'
gh api repos/TylerVigario/beancount-paperless/rulesets/<id>
```

Prove them on a scratch tag, not a release. The release makes its tag as it
publishes, and an immutable release locks the tag as well, so a refusal on a
released tag no longer says which of the two refused. Push
`probe/tag-ruleset` at one commit, then try to move it with
`git push --force origin <another commit>:refs/tags/probe/tag-ruleset`, and
to delete it: both are refused. Removing the probe then takes `enforcement:
disabled` on `tag-protection`, a visible act with a record, turned back on at
once.

## version-tag.json

**`creation`, with the release App its one exemption.** Only a release names a
version. The Release workflow derives the next version from the newest `v`
tag, so a `v` tag anything else made would steer it: a stray `v9.0.0` makes
the next release `v10.0.0`, and a stray `v0.2.0` on `main` leaves 0.2.0 never
published. Under `tag.json`, neither could be deleted. Any other tag stays
open to make.

**`refs/tags/v*` and `refs/tags/v*/**/*`.** Each covers what the other misses.
A ruleset matches a ref as a path and `*` stops at a slash, so `refs/tags/v*`
alone leaves `v9.0.0/x` to anyone, and `refs/tags/v*/**/*` alone leaves
`v9.0.0`. `git tag --list 'v*'` lists both.

**A ruleset of its own.** An exemption reaches every rule of the ruleset that
lists it, so the App's is on `creation` and nothing else, and `tag.json`, which
exempts nobody, keeps every tag from moving, the App's own included.

Prove it by pushing a `v` tag as anyone but the App: the push is refused.
