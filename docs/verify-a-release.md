# Verify a release

Each release on GitHub carries the sdist and the wheel, the same two files PyPI
has, and their provenance. The [GitHub CLI](https://cli.github.com/), `gh`,
checks a file wherever you got it, signed in (`gh auth login`). Below, the
wheel of a release `v<version>`; the sdist,
`beancount_paperless-<version>.tar.gz`, is checked the same way.

**That the file is one the release published.** GitHub attests each release as
it is published, binding its tag to its commit and each file to its digest, and
the release can change neither after.

```sh
gh release verify-asset v<version> beancount_paperless-<version>-py3-none-any.whl \
  --repo TylerVigario/beancount-paperless
```

A pass prints:

```text
Calculated digest for beancount_paperless-<version>-py3-none-any.whl: sha256:<the file's digest>
Resolved tag v<version> to sha1:<the commit the tag names>
Loaded attestation from GitHub API

✓ Verification succeeded! beancount_paperless-<version>-py3-none-any.whl is present in release v<version>
```

**That the Release workflow built it, run from `main`.** The workflow signs the
build's provenance for each file it publishes. GitHub keeps a copy, and the
release attaches it as `provenance.sigstore.json`.

```sh
gh attestation verify beancount_paperless-<version>-py3-none-any.whl \
  --repo TylerVigario/beancount-paperless \
  --signer-workflow TylerVigario/beancount-paperless/.github/workflows/release.yml \
  --source-ref refs/heads/main
```

In a terminal, a pass ends:

```text
✓ Verification succeeded!

The following 1 attestation matched the policy criteria

- Attestation #1
  - Build repo:..... TylerVigario/beancount-paperless
  - Build workflow:. .github/workflows/release.yml@refs/heads/main
  - Signer repo:.... TylerVigario/beancount-paperless
  - Signer workflow: .github/workflows/release.yml@refs/heads/main
```

Out of a terminal it prints nothing when it passes: its exit status is the
answer, 0 for a pass, and 1, with the reason, for anything else.

The provenance names the commit the workflow ran on, which is the parent of the
commit the tag names. The release builds its files before GitHub records the
release's own commit, which adds only the version and the changelog. PyPI shows
each file's provenance as well, from an attestation the same workflow signs as
it uploads.

**That a rebuild matches.** In a clone of the tag, on Linux on x86_64, with uv
at the version on the `&uv` line of its `.github/workflows/ci.yml`,
`sh .github/build.sh dist` builds both files again, byte for byte. The release
builds on Linux on x86_64, and that is the only system CI rebuilds on. The
script doesn't run on Windows.
