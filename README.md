# zystem/ci

The shared GitHub Actions workflows of the zystem projects: one copy of the
checks and the release signing, called by commit hash from each repository.

**Use it** in a repository of zystem for the parts that are the same
everywhere: Scorecard, the DCO check, the Go checks, the short fuzz run of a
pull request, and the release (a signed tag for a library; signed and attested
files for a program). **Do not use it** for what is a project's own (its
build, its tests, its long fuzz run on Buildbot); keep that in the project.

```
caller repository                          zystem/ci @ <sha>
.github/workflows/ci.yml   ── uses ──▶     go-checks.yml, fuzz-pr-go.yml, dco.yml
.github/workflows/release.yml ── uses ──▶  release-go.yml | release-program.yml | release-library.yml
.github/workflows/scorecard.yml ─ uses ─▶  scorecard.yml
                                           └─ checks out its own tools/ at the same <sha>
                                              (job.workflow_repository, job.workflow_sha)
```

## The workflows

| Workflow | What it does | Caller grants |
|---|---|---|
| [`scorecard.yml`](.github/workflows/scorecard.yml) | OpenSSF Scorecard, published, SARIF to code scanning | `security-events: write`, `id-token: write`, `contents: read`, `actions: read` |
| [`dco.yml`](.github/workflows/dco.yml) | every commit of a pull request has `Signed-off-by:` (bots exempt) | `contents: read` |
| [`go-checks.yml`](.github/workflows/go-checks.yml) | `govulncheck ./...` and golangci-lint with the caller's `.golangci.yml`; Go from `go.mod` | `contents: read` |
| [`fuzz-pr-go.yml`](.github/workflows/fuzz-pr-go.yml) | short fuzz run of a Go module through the repository's `tools/fuzz.py` | `contents: read` |
| [`fuzz-pr-libfuzzer.yml`](.github/workflows/fuzz-pr-libfuzzer.yml) | short fuzz run of C/Nim libFuzzer targets through `tools/fuzz.py`, on the runner or in the caller's Docker image | `contents: read` |
| [`release-library.yml`](.github/workflows/release-library.yml) | the tag must be annotated, SSH-signed by a key of the caller's allowed signers, on the default branch; a release with notes and **no files** | `contents: write` |
| [`release-program.yml`](.github/workflows/release-program.yml) | files from an artifact of the caller (and images it pushed): provenance per file (`<file>.intoto.jsonl`), SPDX SBOM + SBOM attestation, `SHA256SUMS` + `SHA256SUMS.sigstore.json`, cosign + provenance of each image, then `gh attestation verify` of everything | `contents: write`, `id-token: write`, `attestations: write`, `packages: write` |
| [`release-go.yml`](.github/workflows/release-go.yml) | as release-program, but builds the Go program itself, in the same job, with the one release command line, each platform twice (the bytes must match); optional CycloneDX SBOM (`cyclonedx: true`, attested too) and OpenVEX (`openvex: true`) | `contents: write`, `id-token: write`, `attestations: write` |

Each file starts with a comment that shows how to call it and lists its
inputs. The fuzz workflows run the contract every repository has:

```
python3 -I tools/fuzz.py --seconds N --corpus DIR --crashes DIR --junit FILE
```

and decide from the JUnit file with [`tools/junit_check.py --fuzz`](tools/junit_check.py):
a missing or cut file, a failed target, or a target that measured less than
90 % of its seconds fails the job.

## How to call them: by commit hash, never by tag or branch

```yaml
jobs:
  go-checks:
    uses: zystem/ci/.github/workflows/go-checks.yml@<40-hex commit> # v0.1.0
```

- Always the full commit hash, with the version as a comment. A tag or a
  branch can be moved; a hash cannot. Scorecard's `Pinned-Dependencies` counts
  it, and Dependabot (`package-ecosystem: github-actions`) moves the hash and
  the comment together in a pull request of the caller, which the caller's CI
  checks.
- The workflow checks out its own helpers (`tools/`) at the very commit the
  caller pinned (`job.workflow_sha`), so a caller never runs code of
  zystem/ci that it did not pin.
- Inside zystem/ci every action is pinned the same way;
  [`tools/check_pins.py`](tools/check_pins.py) fails CI otherwise.
- Every step is one program with its arguments; the logic is in the Python
  helpers of `tools/`, run with `python3 -I`, tested in CI with JUnit XML.

## Verify a release made by these workflows

The signer of every attestation and signature is the reusable workflow, so the
check names it (for release-go.yml, replace the workflow name):

```
gh attestation verify talplate-linux-amd64 --repo zystem/talplate \
  --signer-workflow zystem/ci/.github/workflows/release-go.yml
cosign verify-blob --bundle SHA256SUMS.sigstore.json \
  --certificate-identity-regexp '^https://github\.com/zystem/ci/\.github/workflows/release-go\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-github-workflow-repository zystem/talplate SHA256SUMS
sha256sum -c SHA256SUMS
```

With `cyclonedx: true` the CycloneDX SBOM is attested as well:

```
gh attestation verify talplate-linux-amd64 --repo zystem/talplate \
  --signer-workflow zystem/ci/.github/workflows/release-go.yml \
  --predicate-type https://cyclonedx.org/bom
```

Run on 2026-12-20 on the files of talplate v0.3.2 (the first release made by
`release-go.yml`, zystem/ci v0.1.1). `gh attestation verify` on a terminal
prints this (the terminal's colour codes removed; when its output is not a
terminal it prints nothing, and the exit code is 0 either way):

```
Loaded digest sha256:4e1cd7560705fdd0b3cf4f23a0ee2379aab2d021cd4b07fd7903887da72e0dde for file://talplate-linux-amd64
Loaded 1 attestation from GitHub API

The following policy criteria will be enforced:
- Predicate type must match:................ https://slsa.dev/provenance/v1
- Source Repository Owner URI must match:... https://github.com/zystem
- Source Repository URI must match:......... https://github.com/zystem/talplate
- Subject Alternative Name must match regex: ^https://github\.com/zystem/ci/\.github/workflows/release-go\.yml(@(refs/.*|[0-9a-fA-F]+))?$
- OIDC Issuer must match:................... https://token.actions.githubusercontent.com

✓ Verification succeeded!

The following 1 attestation matched the policy criteria

- Attestation #1
  - Build repo:..... zystem/talplate
  - Build workflow:. .github/workflows/release.yml@refs/tags/v0.3.2
  - Signer repo:.... zystem/ci
  - Signer workflow: .github/workflows/release-go.yml@cb5dca8982178801a4f1a679f706a5150badbf60
```

`cosign verify-blob` prints `Verified OK`; `sha256sum -c SHA256SUMS` prints
`OK` for each of the 8 files (the binaries, LICENSE and the three documents).
The same checks passed for all four binaries, with `--bundle
<file>.intoto.jsonl`, with `--predicate-type https://spdx.dev/Document/v2.3`
and with `--predicate-type https://cyclonedx.org/bom`. Not run: the darwin
binaries themselves.

A release made by `release-program.yml` with images is checked the same way,
plus each image by its digest (the digests are in the release notes). Run on
2026-12-20 on imagepin v0.2.5, the first release made by `release-program.yml`
(zystem/ci v0.1.1):

```
gh attestation verify imagepin-0.2.5.tgz --repo zystem/imagepin \
  --signer-workflow zystem/ci/.github/workflows/release-program.yml \
  --bundle imagepin-0.2.5.tgz.intoto.jsonl
gh attestation verify oci://ghcr.io/zystem/imagepin@sha256:da542226be3ca486ed21f70a734e69e49df46c7afdc67116d063ffbbc5cf0ef9 \
  --repo zystem/imagepin --signer-workflow zystem/ci/.github/workflows/release-program.yml
cosign verify ghcr.io/zystem/imagepin@sha256:da542226be3ca486ed21f70a734e69e49df46c7afdc67116d063ffbbc5cf0ef9 \
  --certificate-identity-regexp '^https://github\.com/zystem/ci/\.github/workflows/release-program\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-github-workflow-repository zystem/imagepin
```

All exited 0: for the tgz with `--bundle` and with `--predicate-type
https://spdx.dev/Document/v2.3`; for the image and for the chart
`ghcr.io/zystem/charts/imagepin@sha256:1b02f845…` with `gh attestation verify
oci://…` and `cosign verify`. `cosign verify-blob` of `SHA256SUMS` (identity
`release-program.yml`) printed `Verified OK`; `sha256sum -c` printed `OK` for
the tgz and the SBOM. The output of `cosign verify` (the JSON of the
signatures) is not shown here.

A library's release is only its tag:

```
git -c gpg.ssh.allowedSignersFile=docs/allowed_signers tag -v vX.Y.Z
```

## SLSA level

- `release-program.yml`: **Build L2**. The files are built by the caller's own
  job; the workflow attests and signs them.
- `release-go.yml`: aims at **Build L3**: the build and the signing run in the
  reusable workflow, in one job the caller's steps cannot reach. **Claimed as
  L2 until that is checked** (not run yet).

## What was run, and what was not (2026-12-20)

- Run: the tests of `tools/` (unittest, JUnit XML), actionlint v1.7.12 with
  shellcheck, `tools/check_pins.py`, and the fixture's `tools/fuzz.py` on this
  machine. The CI of this repository calls `dco.yml`, `go-checks.yml` and
  `fuzz-pr-go.yml` on [`testdata/gomod`](testdata/gomod).
- Run for real (2026-12-20): `release-library.yml` (zystem/ci v0.1.0 and
  v0.1.1), `release-go.yml` (talplate v0.3.2), `release-program.yml`
  (imagepin v0.2.5, with an image and a chart), both verified as above;
  `fuzz-pr-libfuzzer.yml` (imagepin, on a pull request), `scorecard.yml`
  (zystem/ci, talplate and imagepin on `main`).
- Not run: the SLSA Build L3 check of `release-go.yml` (it stays L2).
- actionlint v1.7.12 does not know `job.workflow_repository` and
  `job.workflow_sha` (added by GitHub on 2026-09-03);
  [`tools/actionlint.py`](tools/actionlint.py) drops exactly those reports and
  prints how many.

## Other documents

- Report a vulnerability: [SECURITY.md](SECURITY.md)
- Contribute (DCO, tests): [CONTRIBUTING.md](CONTRIBUTING.md)
- Changes: [CHANGELOG.md](CHANGELOG.md)
