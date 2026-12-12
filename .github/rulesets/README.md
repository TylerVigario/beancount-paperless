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

**Two checks must pass.** `required_status_checks` requires each by its
job's `name:`, so renaming either job means changing this file with it:

- `Validate PR title`, in `commit-convention.yml`: the title, which becomes
  the commit, is a Conventional Commit.
- `Every known vulnerability in uv.lock is fixed or set aside`, in `ci.yml`:
  any advisory against a locked package fails it, whatever its severity,
  unless `.github/audit.toml` sets it aside with a reason and a date.

`Lint main`, the check of what lands, is not required and must never be: it
runs only on a push to `main`, so a pull request would wait for it forever.
`strict_required_status_checks_policy` is `false`, since neither check's
result depends on what else has merged to `main` since it ran.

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
