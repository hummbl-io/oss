# Release Discipline

All packages in this monorepo must follow this release process. No exceptions.

## Tag contract (one string)

Canonical tag shape, parsed by `.github/workflows/publish-pypi.yml`:

```
python/<package>/v<version>
```

For a new, approved version (replace both placeholders):

```bash
git tag python/<package>/v<new-version>
git push origin python/<package>/v<new-version>
```

Do not recreate or push an existing release tag.

The workflow extracts `package` and `version` by stripping the `python/`
prefix and splitting on `/v`. A tag that does not match
`python/<package>/v*` **will not start the workflow**.

### Legacy tags (do not reuse this shape)

These existing tags are **not** in the workflow filter:

- `hummbl-governance/v1.4.2`
- `hummbl/v0.1.0`
- `hummbl-kernel/v0.1.0`

They remain as historical refs. New publishes use `python/<package>/v*`
only.

### Known-bad tag — do not re-run (issue #143)

Operator disposition 2026-09-07: **leave and ignore** origin tag
`python/hummbl-governance/v1.5.0` (SHA `4d40da8`). At that disposition,
live PyPI was `hummbl-governance==1.4.2`. Re-running Publish on that tag
remains prohibited. The separately published [1.5.1 artifacts](https://pypi.org/pypi/hummbl-governance/1.5.1/json)
use `python/hummbl-governance/v1.5.1` and release commit
`a8ad4c3150a8357df28f488c51cdda6c5215b8f6`; this does not rehabilitate the
known-bad 1.5.0 tag.

- Do **not** re-run the Publish workflow on `python/hummbl-governance/v1.5.0`.
- Do **not** delete or retarget that tag unless a later operator instruction
  says so (tag move is irreversible for consumers who fetched the ref).
- The workflow step `Refuse known-bad governance v1.5.0 tag (issue 143)`
  must stay. If 1.5.0 is ever meant to ship, cut a **new** tag on the
  intended release commit after registry/README/`docs/architecture/PACKAGES.md` match.

`hummbl-bus==0.2.0` is on PyPI (2026-08-27) without a matching
`python/hummbl-bus/v0.2.0` tag in this repo. Do not publish another bus
version until that provenance gap is documented in the package changelog
or backfilled from the matching commit. The current [0.2.1 artifacts](https://pypi.org/pypi/hummbl-bus/0.2.1/json)
have a separate canonical `python/hummbl-bus/v0.2.1` tag; their availability
does not backfill the missing 0.2.0 tag. As of 2026-11-01, the package
`CHANGELOG.md` also lacks version sections for 0.2.0 and 0.2.1; document
both releases and the provenance gap before the next bus release.

## Rules

1. **No manual uploads.** Never use `twine upload` locally. All PyPI publishes go through the GitHub Actions trusted-publishing workflow (`.github/workflows/publish-pypi.yml`) using `pypa/gh-action-pypi-publish` with OIDC. No API tokens. The workflow is split into a `build` job (no `id-token`) and a `publish` job (`id-token: write`, `environment: pypi`) so build-time code never has access to the OIDC token.

2. **No releases from unmerged branches.** The source being released must be on `main`. The workflow enforces this with a `git merge-base --is-ancestor` check — a tag not on main will fail the build. Merge the feature branch to `main` before tagging.

3. **Tag the merge commit, not the feature branch commit.** After merging, tag the resulting merge commit on `main` with the canonical shape above.

4. **Version must match.** The version in `pyproject.toml` on the tagged commit must match the version in the tag name. The workflow enforces this with a comparison step — a mismatch will fail the build. Keep `pyproject.toml` and any `__init__.py` / `governance.yml` versions in sync.

5. **One tag per release.** Never reuse a tag. Never move a tag. If a release is bad, yank it on PyPI and cut a new version. The workflow does NOT use `skip-existing` — a duplicate upload will fail loudly, signaling a possible tag reuse or manual upload that needs investigation.

### One-time exception: hummbl-governance 2.0.0

On 2027-01-01 the owner approved preparing `hummbl-governance` 2.0.0 for release from the owner's
computer instead of the publish workflow. This sets aside rule 1 for that version only. Rules 2
to 5 still apply. Publishing it needs a separate yes from the owner.

- Build the files from the merge commit on `main` with the hash-locked build tools, and run the
  package tests first.
- After the upload, compare the SHA-256 of both files on PyPI with the local files. Then tag that
  commit, and list the commit and both hashes in the GitHub Release. Do this whatever the workflow
  does.
- The uploaded files have no PyPI provenance and no GitHub build attestation.
- Pushing the tag starts the publish workflow, which makes its own build. An attestation from that
  run covers its own files, not the uploaded ones. Its upload must fail because the files already
  exist. Look into any earlier failure, and do not re-run it. A failed run does not show that the
  release was published or that the hashes match.

**Result:** the owner approved publishing and uploaded both files on 2027-01-02 (UTC). Their
SHA-256 values on PyPI match the local build of `19f93ad4` and are in the GitHub Release. The
tag's workflow run stopped before its first step, so it built and uploaded nothing.

## Why

- **Provenance integrity**: consumers and auditors must be able to trace any PyPI artifact back to an exact git commit via the tag. Manual uploads from feature branches break this traceability (see the 2026-08-21 provenance discrepancy where PyPI 1.4.0 was built from an unmerged branch commit, not the v1.4.0 tag).
- **Trusted publishing**: OIDC-based trusted publishing eliminates API tokens from the supply chain. `twine upload` requires a token, reintroducing a secret that can be leaked or stolen.
- **Build/publish separation**: the PyPA-recommended two-job pattern ensures build-time dependencies (e.g., a compromised `setuptools` or `build` package) cannot access the OIDC token. Only the publish job has `id-token: write`.
- **Reproducibility**: `git checkout <tag>` must produce the same source that was built and published. Tags on unmerged branches violate this.

## Pre-release checklist

1. Version bumped in `pyproject.toml` (and `__init__.py`, `governance.yml` if applicable)
2. `CHANGELOG.md` updated with a `## [<version>]` section
3. Feature branch merged to `main`
4. `main` is green (CI passing)
5. Tag created on the merge commit: `git tag python/<package>/v<version>`
6. Tag pushed: `git push origin python/<package>/v<version>`
7. Workflow triggered and completed — `build`, `publish`, and `verify-publish` jobs pass
8. Verify on PyPI: artifact exists, version matches, "Uploaded using Trusted Publishing? Yes", and PEP 740 provenance resolves (HTTP 200) at `https://pypi.org/integrity/<package>/<version>/<filename>/provenance`

### MCP Registry listing for hummbl-governance

`hummbl-governance` 2.0.0 has been listed in the MCP Registry as
`io.github.hummbl-io/hummbl-governance` since 2027-01-02 (UTC). The owner approved and submitted it
from `packages/python/hummbl-governance/server.json`. For each later version:

1. Bump both versions in `server.json` with `pyproject.toml`. A test checks that they match.
2. Publish the release to PyPI and confirm `uvx hummbl-governance@<version>` starts.
3. Get owner approval, then submit the listing.

## Workflow-enforced gates

The publish workflow (`publish-pypi.yml`) enforces these checks automatically:

| Gate | How | Fails if |
|------|-----|----------|
| Tag on main | `git merge-base --is-ancestor $GITHUB_SHA origin/main` | Tag is not an ancestor of main |
| Version match | Compare `pyproject.toml` version to tag version | Versions differ |
| Build/publish separation | Two jobs; only publish has `id-token: write` | Build-time code cannot access OIDC token |
| No silent skips | `skip-existing` is not set (defaults to false) | Duplicate upload fails loudly |
| OIDC only | `pypa/gh-action-pypi-publish` with no `password` input | No API token in workflow |

The workflow also runs package tests, builds an SBOM, signs artifacts
with Sigstore, attests provenance, and opens a GitHub Release for the
tag. Those steps exist in YAML; they only run when the tag matches the
filter.

## Provenance and attestation (issue #345 A-10)

Every real tag publish must satisfy three independent guarantees, checked by the
`verify-publish` job after `publish`:

1. **PyPI PEP 740 provenance** — the pypa publish action runs with
   `attestations` enabled (default), so the uploaded wheel and sdist carry
   PEP 740 attestations. Verified at
   `https://pypi.org/integrity/<package>/<version>/<filename>/provenance`
   (HTTP 200).
2. **GitHub repo attestation** — `actions/attest-build-provenance` runs before
   the PyPI upload and is verifiable with
   `gh attestation verify <file> --repo hummbl-io/oss`.
3. **GitHub Release** — created for the tag, carrying the wheel, sdist,
   `checksums-sha256.txt`, and `sbom.json`.

The publish job is ordered **fail-closed**: checksums, provenance attestation,
and Sigstore signing run before the irreversible PyPI upload, so a failure
before the upload publishes nothing. `verify-publish` then re-checks all three
against live external state and fails the run if any is missing.

**Provenance epoch:** GitHub-attestation and Release guarantees are enforced
from 2026-10-31 (this workflow change). Historical artifacts published earlier
may lack a GitHub repo attestation or Release: `hummbl-bus 0.2.1` (its
attestation step failed on a multi-glob `subject-path`; PEP 740 is present) and
`hummbl-cognition 0.1.0` (not produced by this workflow — no tag or run). Those
versions are exempt until superseded by a patch release published through this
workflow; PyPI forbids re-uploading an existing version.

`hummbl-governance 2.0.0` is the one later exception. It has a GitHub Release with the wheel, sdist
and `checksums-sha256.txt`, but no PyPI provenance, GitHub attestation or `sbom.json`. See
"One-time exception: hummbl-governance 2.0.0" above.

### Verify the files a consumer receives

For a stable release, run this from the repository root with Python 3.11+
and an authenticated GitHub CLI that supports
[`gh attestation verify`](https://cli.github.com/manual/gh_attestation_verify)
with `--signer-workflow`, `--source-ref` and `--source-digest`.

```bash
python3 tools/verify_pypi_release.py hummbl-cognition 0.2.0
```

The verifier reads the [PyPI release metadata](https://docs.pypi.org/api/json/)
and GitHub release asset digests, then downloads the wheel and source archive
from PyPI into a temporary directory. It checks the SHA-256 of each file
against both services and verifies each GitHub build attestation against
`hummbl-io/oss`, `.github/workflows/publish-pypi.yml`, the release tag and
the commit that tag currently resolves to. It never unpacks or installs the files.

On success, save the JSON output with the release review. It records the tag,
commit, workflow, filenames, sizes and digests. Compare the commit with the
approved release commit. The script does not establish that the tag has never
moved, check PyPI attestations or assess package behavior.

This check expects one non-yanked `py3-none-any` wheel and one non-yanked
`.tar.gz` source archive, each at most 64 MiB, with an X.Y.Z version. A
nonzero exit means verification is incomplete. Check the reported error
before using either file, including for historical releases without attestations.
It fails for `hummbl-governance 2.0.0`, which has no attestation.
To exercise the verifier offline, run `python3 tools/test_verify_pypi_release.py`.

### TestPyPI rehearsal

`workflow_dispatch` runs the same build and publish path against TestPyPI
without consuming a real version or creating a Release:

- Configure a TestPyPI Trusted Publisher for the package: owner `hummbl-io`,
  repo `oss`, workflow `publish-pypi.yml`, environment `testpypi`.
- Dispatch the workflow with `package`, `version` (must match
  `pyproject.toml`), and the default `repository_url`
  (`https://test.pypi.org/legacy/`).
- Confirm the run reaches the PyPI publish step and that a TestPyPI PEP 740
  provenance document exists at
  `https://test.pypi.org/integrity/<package>/<version>/<filename>/provenance`.

`verify-publish` and the GitHub Release step are tag-only and skip on dispatch.

## Repository configuration requirements

These must be configured outside the workflow file:

- **PyPI trusted publisher**: for each package, configure on pypi.org with owner `hummbl-io`, repo `oss`, workflow `publish-pypi.yml`, environment `pypi`
- **GitHub `pypi` environment**: retain the environment used by trusted publishing. Any wait timer follows the owner's explicit disposition; approval settings must not make the owner depend on another person, account, or agent to publish.
- **Owner merge authority**: `main` enforces `required_status_checks: ["ci-ok"]`, required commit signatures, and `enforce_admins: true`, while required pull-request reviewer counts remain 0 so the owner never depends on another person, account, or agent to approve decisions or merges.
- **Tag protection**: prevent force-pushing or deleting tags
- **No PyPI API tokens**: remove any legacy API tokens from PyPI account settings; trusted publishing replaces them

## Yank and rollback

If a release is bad:
1. **Yank on PyPI**: `pip download hummbl-governance==<version>` will still work but `pip install` won't pick it up by default
2. **Do NOT move the tag** — leave it pointing to the bad commit for audit trail
3. **Cut a new version**: bump version, merge to main, tag, push
4. **Document** the yank in `CHANGELOG.md` under the new version

## Pre-releases (alpha/beta/rc)

Pre-release tags follow the same contract:
`python/hummbl-governance/v1.5.0a1`,
`python/hummbl-governance/v1.5.0b1`,
`python/hummbl-governance/v1.5.0rc1`.
Use PyPI's pre-release handling — consumers must opt in with `--pre`.

## Adding a new package

1. Create `packages/python/<name>/` with source and `pyproject.toml`
2. Add the tag pattern `python/<name>/v*` to `.github/workflows/publish-pypi.yml`
3. Add `<name>` to the CI package matrix in `.github/workflows/ci.yml`
4. Add a row to README, `AGENTS.md`, and `docs/architecture/PACKAGES.md`
5. Configure the trusted publisher on pypi.org (owner `hummbl-io`, repo `oss`, workflow `publish-pypi.yml`, environment `pypi`)
6. Document the package in `packages/python/<name>/README.md`
