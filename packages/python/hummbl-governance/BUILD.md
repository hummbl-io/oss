# BUILD.md — Reproducible Build

**Package**: `hummbl-governance` 1.5.0
**Runtime dependencies**: none (stdlib-only)
**Build backend**: `setuptools.build_meta`
**Verified**: 2026-09-22 on Anvil — two consecutive builds produced
bit-identical wheels.

## Pinned build toolchain

| Tool | Version used in verification |
|---|---|
| Python | 3.11+ (verified on the host interpreter) |
| setuptools | 78.1.0 |
| pip | 26.1.2 |

Wheel hashes are conditioned on the build-backend version: the expected
hash below is valid for setuptools 78.1.0. A different setuptools version
may produce a different (still internally reproducible) hash — record the
backend version alongside the artifact hash when comparing.

## Exact build commands

```bash
# From the package root (`packages/python/hummbl-governance` inside the oss monorepo)
SOURCE_DATE_EPOCH=1700000000 python -m pip wheel . \
    --no-deps --no-build-isolation --wheel-dir dist/
```

`SOURCE_DATE_EPOCH` fixes archive timestamps; `--no-build-isolation`
uses the ambient backend instead of fetching one (also the only mode that
works offline — see hummbl-compliance `docs/air-gap-execution-receipt.md`).

## Expected output hash (setuptools 78.1.0)

```
hummbl_governance-1.5.0-py3-none-any.whl
sha256: c91af4dee318e341e7a5ec114687baacfd83ac6360e74381fb1e8b28e97949b6
```

## Verification

```bash
SOURCE_DATE_EPOCH=1700000000 python -m pip wheel . \
    --no-deps --no-build-isolation --wheel-dir verify/

sha256sum verify/hummbl_governance-1.5.0-py3-none-any.whl
# or: python -c "import hashlib; print(hashlib.sha256(open('verify/hummbl_governance-1.5.0-py3-none-any.whl','rb').read()).hexdigest())"
```

Match the hash against the expected value above. A mismatch means either
the toolchain differs (check `setuptools.__version__` first) or the source
tree differs — both are meaningful signals, neither is silent.

## Release attestation verification (GAP-8)

**2.0.0 is an exception.** The owner uploaded it from their own computer, so it has no Sigstore
bundle, no GitHub attestation and no SBOM attached to its release. The attestation commands below
fail for it. Compare the file with `checksums-sha256.txt` on the
[2.0.0 release](https://github.com/hummbl-io/oss/releases/tag/python/hummbl-governance/v2.0.0) instead:

```bash
pip download --no-deps hummbl-governance==2.0.0 -d ./dl
gh release download python/hummbl-governance/v2.0.0 --repo hummbl-io/oss \
    --pattern checksums-sha256.txt --dir ./dl
cd dl && sha256sum --ignore-missing -c checksums-sha256.txt
```

`OK` means your file is the same as the one in the GitHub release. It does not prove where the file
was built.

The standard `publish-pypi.yml` workflow produces signed provenance for release tags
(`python/hummbl-governance/v*`). Older releases vary: 1.6.0 has both kinds below, and 1.5.1 has the
GitHub attestation but no Sigstore bundles attached.

- **Sigstore signature** — `sigstore/gh-action-sigstore-python` signs
  `dist/*.whl` and `dist/*.tar.gz` keyless (GitHub OIDC → Fulcio →
  Rekor). Bundles upload as workflow artifacts and accompany the
  GitHub Release.
- **in-toto provenance** — `actions/attest-build-provenance` emits a
  signed in-toto Statement (SLSA provenance predicate) bound to the
  artifact digests, stored in the repo's attestation store.

Verify a downloaded release wheel:

```bash
# Sigstore bundle (needs: pip install sigstore)
sigstore verify identity --bundle hummbl_governance-<ver>-py3-none-any.whl.sigstore.json \
    --cert-identity https://github.com/hummbl-io/oss/.github/workflows/publish-pypi.yml@refs/tags/python/hummbl-governance/v<ver> \
    --cert-oidc-issuer https://token.actions.githubusercontent.com \
    hummbl_governance-<ver>-py3-none-any.whl

# GitHub attestation (needs: gh CLI >= 2.49)
gh attestation verify hummbl_governance-<ver>-py3-none-any.whl \
    --repo hummbl-io/oss
```

A valid attestation proves the artifact was built by `publish-pypi.yml`
on a GitHub-hosted runner from this repo at the tagged commit. It does
not by itself prove bit-for-bit equality with a local rebuild — that is
what the hash above is for. The two checks compose: attestation proves
*where it came from*, the hash proves *what it contains*.

Receipt-format mapping to in-toto:
`hummbl-compliance` `docs/intoto-execution-receipt-mapping-v0.1.md`.

## Known limitations

- sdist reproducibility was not verified in this pass (wheel-only claim).
- The hash is per-backend-version, not universal; this doc records the
  verified toolchain.
- Reproducibility covers this repo's packaging only; it does not attest
  the interpreter or OS.
- Attestation verification requires the artifact to have been published
  by the tag workflow; locally-built wheels have no attestation.
