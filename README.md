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
| [`dependency-review.yml`](.github/workflows/dependency-review.yml) | a pull request that adds or updates a dependency with a known vulnerability (at or above `fail-on-severity`, default high) or, with `allow-licenses`, under another license fails (since v0.1.7) | `contents: read` |
| [`go-checks.yml`](.github/workflows/go-checks.yml) | `govulncheck ./...` and golangci-lint with the caller's `.golangci.yml`; Go from `go.mod` | `contents: read` |
| [`fuzz-pr-go.yml`](.github/workflows/fuzz-pr-go.yml) | short fuzz run of a Go module through the repository's `tools/fuzz.py` | `contents: read` |
| [`fuzz-pr-libfuzzer.yml`](.github/workflows/fuzz-pr-libfuzzer.yml) | short fuzz run of C/Nim libFuzzer targets through `tools/fuzz.py`, on the runner or in the caller's Docker image | `contents: read` |
| [`release-library.yml`](.github/workflows/release-library.yml) | the tag must be annotated, SSH-signed by a key of the caller's allowed signers, on the default branch; a release with notes and **no files** | `contents: write` |
| [`release-program.yml`](.github/workflows/release-program.yml) | files from an artifact of the caller (and images it pushed): provenance per file (`<file>.intoto.jsonl`), SPDX SBOM + SBOM attestation, `SHA256SUMS` + `SHA256SUMS.sigstore.json`, cosign + provenance of each image, then `gh attestation verify` of everything | `contents: write`, `id-token: write`, `attestations: write`, `packages: write` |
| [`nim-analyzer.yml`](.github/workflows/nim-analyzer.yml) | nim-analyzer on the project files of a Nim project: SARIF to code scanning, JUnit XML and SARIF as an artifact, the verdict from the JUnit XML (since v0.1.3, see [nim-analyzer](#nim-analyzer-nim-projects)) | `contents: read`, `security-events: write` |
| [`nph.yml`](.github/workflows/nph.yml) | the Nim files of a project are formatted by nph (the style of the Nim projects): nph v0.7.0 pinned by SHA-256, one JUnit test case per file, no input skips a file (since v0.1.3) | `contents: read` |
| [`release-go.yml`](.github/workflows/release-go.yml) | as release-program, but builds the Go program itself, in the same job, with the one release command line, each platform twice (the bytes must match); optional CycloneDX SBOM (`cyclonedx: true`, attested too), OpenVEX (`openvex: true`) and deb, rpm and AppImage (`packages`, since v0.1.3, see [Packages](#packages-deb-rpm-appimage)) | `contents: write`, `id-token: write`, `attestations: write` |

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
    uses: zystem/ci/.github/workflows/go-checks.yml@5a16653eef6f69ffbe54e34341fe89508c799501 # v0.1.6
```

- Always the full commit hash, with the version as a comment. A tag or a
  branch can be moved; a hash cannot. Scorecard's `Pinned-Dependencies` counts
  it. A bot moves the hash and the comment together in a pull request of the
  caller, which the caller's CI checks: **Renovate in a Nim project,
  Dependabot in every other** (Go and the rest). Not both in one repository.

  Dependabot, `.github/dependabot.yml`:

  ```yaml
  version: 2
  updates:
    - package-ecosystem: github-actions
      directory: /
      schedule:
        interval: weekly
  ```

  Renovate, `renovate.json`. The Nim projects of zystem are run by the
  self-hosted Renovate of zystem/renovatebot (a scheduled workflow and a
  GitHub App), not by the hosted Mend app; the rules every Nim project needs
  are its preset `nim`:

  ```json
  {
    "$schema": "https://docs.renovatebot.com/renovate-schema.json",
    "extends": ["config:best-practices", "github>zystem/renovatebot:nim"]
  }
  ```

  - `config:best-practices` pins every action by digest with its version
    comment (the reusable workflows of zystem/ci among them) and every Docker
    base image by digest. Do not narrow it with `enabledManagers`: the
    actions, the Dockerfile digests and the Nim pins are all to be updated.
  - The preset keeps the runner label (`ubuntu-24.04` is a decision, not an
    update), groups the Nim of the workflows (`nim-version:`) and of a
    Dockerfile (`ARG NIM_VERSION=`) into one pull request, and updates the
    `.nimble` pins: `requires "https://github.com/o/r#v1.2.3"` and
    `requires "name == x.y.z"` (the repository of each name from the registry
    of Nim packages). A minimum (`>=`) is not touched.
  - A Dockerfile has one `ARG NIM_VERSION=` that the download URL and `PATH`
    use, and one `ARG NIM_SHA256=` next to it. The self-hosted Renovate writes
    the SHA-256 that nim-lang.org publishes into the same pull request
    (a `postUpgradeTasks` command, which the hosted app cannot run).
  - The repository is then added to the `autodiscoverFilter` of
    zystem/renovatebot, and the hosted Mend app is removed from it, so that
    only one bot opens pull requests. zystem/renovatebot is private: the
    preset can be read only by that Renovate.

  Not run yet: the preset loaded from zystem/renovatebot by a real run, and
  the SHA-256 written in a real Nim pull request. Renovate 45.47.1 found the
  `.nimble` updates of imagepin with this preset in a lookup run
  (`platform=local`, 2026-12-21).
- The workflow checks out its own helpers (`tools/`) at the very commit the
  caller pinned (`job.workflow_sha`), so a caller never runs code of
  zystem/ci that it did not pin.
- Inside zystem/ci every action is pinned the same way;
  [`tools/check_pins.py`](tools/check_pins.py) fails CI otherwise.
- Every step is one program with its arguments; the logic is in the Python
  helpers of `tools/`, run with `python3 -I`, tested in CI with JUnit XML.

## Copy these blocks (v0.1.6)

The one source of the `uses:` lines for every project. Copy the block, keep the
caller's job id as written (the required check is `<job id> / <job name>`), and
pin the same hash in every block of the project. Each block is a whole file
under `.github/workflows/` unless it says "a job of".

**dco.yml** (required check `dco / Signed-off-by`):

```yaml
name: dco
on:
  pull_request:
permissions:
  contents: read
jobs:
  dco:
    uses: zystem/ci/.github/workflows/dco.yml@5a16653eef6f69ffbe54e34341fe89508c799501 # v0.1.6
```

**scorecard.yml** (a minute of the project's own, not :00; no required check):

```yaml
name: scorecard
on:
  push:
    branches: [main]
  branch_protection_rule:
  schedule:
    - cron: "27 6 * * 3"
permissions: read-all
jobs:
  scorecard:
    permissions:
      security-events: write
      id-token: write
      contents: read
      actions: read
    uses: zystem/ci/.github/workflows/scorecard.yml@5a16653eef6f69ffbe54e34341fe89508c799501 # v0.1.6
```

**go-checks**, a job of the project's CI (Go only; required checks
`go-checks / govulncheck` and `go-checks / golangci-lint`; the project keeps
its `.golangci.yml`):

```yaml
  go-checks:
    uses: zystem/ci/.github/workflows/go-checks.yml@5a16653eef6f69ffbe54e34341fe89508c799501 # v0.1.6
    with:
      working-directory: .   # the folder of go.mod
```

For the scheduled govulncheck run, the same job in a workflow with
`on: schedule` (a minute of its own) and `permissions: contents: read`.

**Fuzzing on a pull request** (needs `tools/fuzz.py` with the contract above;
required check `fuzz / tools/fuzz.py`). Go:

```yaml
name: fuzz
on:
  pull_request:
permissions:
  contents: read
jobs:
  fuzz:
    uses: zystem/ci/.github/workflows/fuzz-pr-go.yml@5a16653eef6f69ffbe54e34341fe89508c799501 # v0.1.6
    with:
      seconds: 300
      cache: true   # only when tools/fuzz.py knows --cache
```

Nim or C (libFuzzer; `dockerfile` empty runs on the runner itself):

```yaml
name: fuzz
on:
  pull_request:
permissions:
  contents: read
jobs:
  fuzz:
    uses: zystem/ci/.github/workflows/fuzz-pr-libfuzzer.yml@5a16653eef6f69ffbe54e34341fe89508c799501 # v0.1.6
    with:
      seconds: 300
      dockerfile: tools/fuzz/Dockerfile   # or "" for the runner
      cache: true                         # only when tools/fuzz.py knows --cache
```

**Release of a library** (a signed tag, no files; `docs/allowed_signers` holds
the maintainers' SSH keys):

```yaml
name: release
on:
  push:
    tags: ["v[0-9]+.[0-9]+.[0-9]+"]
permissions:
  contents: read
jobs:
  test:
    uses: ./.github/workflows/ci.yml   # the project's CI, with on: workflow_call
  release:
    needs: test
    permissions:
      contents: write
    uses: zystem/ci/.github/workflows/release-library.yml@5a16653eef6f69ffbe54e34341fe89508c799501 # v0.1.6
    with:
      allowed-signers: docs/allowed_signers
```

**Release of a Go program** (built inside the workflow; the program has
`var version` and `var commit` in package main):

```yaml
name: release
on:
  push:
    tags: ["v[0-9]+.[0-9]+.[0-9]+"]
permissions:
  contents: read
jobs:
  test:
    uses: ./.github/workflows/ci.yml
  release:
    needs: test
    permissions:
      contents: write
      id-token: write
      attestations: write
    uses: zystem/ci/.github/workflows/release-go.yml@5a16653eef6f69ffbe54e34341fe89508c799501 # v0.1.6
    with:
      name: myprog
      main: ./cmd/myprog
      include: LICENSE
      # cyclonedx: true   # also <name>.cdx.json, attested
      # openvex: true     # also <name>.openvex.json
```

**Release of any other program** (the project's own job builds the files and
pushes its images; this workflow attests, signs, verifies and publishes):

```yaml
name: release
on:
  push:
    tags: ["v[0-9]+.[0-9]+.[0-9]+"]
permissions:
  contents: read
jobs:
  build:
    # the project's own build: checks the tag, builds, pushes the image,
    # then actions/upload-artifact with name: dist
    outputs:
      digest: ${{ steps.image.outputs.digest }}
  release:
    needs: build
    permissions:
      contents: write
      id-token: write
      attestations: write
      packages: write   # GitHub checks it even when no image is passed
    uses: zystem/ci/.github/workflows/release-program.yml@5a16653eef6f69ffbe54e34341fe89508c799501 # v0.1.6
    with:
      artifact: dist
      files: |
        myprog-*.tgz
      images: ghcr.io/OWNER/myprog@${{ needs.build.outputs.digest }}
```

Verify the release with `--signer-workflow
zystem/ci/.github/workflows/<the release workflow>.yml` (next section). A gap
(a file the project must keep, an input that is missing) is told to the
zystem/ci session; a project does not keep its own patched copy.

## Packages (deb, rpm, AppImage)

*Since v0.1.3.*

A program that a person runs on a host (not a cluster service, not a library)
publishes, next to the binary, a deb, an rpm and an AppImage. `release-go.yml`
makes them with [`tools/package.py`](tools/package.py) from **the binaries it
just built** (copied, never built again, so a package carries the same bytes as
the archive and the image), each run twice and the job fails unless both runs
give the same bytes. Each package is attested, listed in the signed
`SHA256SUMS` and verified like every other file.

```yaml
    with:
      name: myprog
      main: ./cmd/myprog
      packages: deb rpm appimage          # any of the three; empty (the default) = none
      # nfpm-config: packaging/nfpm.yaml   # default
      # appimage-dir: packaging/appimage   # default
```

What the project keeps in its repository:

- **`packaging/nfpm.yaml`**: what is in the deb and the rpm (files, systemd unit,
  scripts). Three words are filled in before nfpm runs: `${BUILD_DIR}` (a folder
  with the binary under the name of the program: `${BUILD_DIR}/myprog`),
  `${VERSION}` (the tag without the `v`) and `${ARCH}` (`amd64` or `arm64`).
- **`packaging/appimage/`**: `myprog.desktop`, an icon `myprog.png` or
  `myprog.svg`, and optionally `AppRun`; without it `AppRun` is a link to the
  binary.

| Kind | Made for | File | Tool (pinned by version and SHA-256) |
|---|---|---|---|
| deb | linux/amd64, linux/arm64 | `<name>_<version>_<arch>.deb` | nfpm 2.49.2 |
| rpm | linux/amd64, linux/arm64 | `<name>-<version>-1.<arch>.rpm` | nfpm 2.49.2 |
| AppImage | linux/amd64, linux/arm64 | `<name>-<version>-<x86_64 or aarch64>.AppImage` | appimagetool 1.9.1 and the AppImage runtime 20251108 |

Every file gets the time of the commit (`SOURCE_DATE_EPOCH`). The tools are
downloaded during the release and checked against the sums in `package.py`
before they run; a different file stops the release. Limits: one binary per
package (a program with two binaries, such as hsmgate, keeps its own builder for
now); `release-program.yml` has no such input yet (its files are built by the
caller, so the caller makes the packages and passes them as `files`).

## nph (the code style of Nim projects)

*Since v0.1.3.*

```yaml
jobs:
  nph:
    uses: zystem/ci/.github/workflows/nph.yml@<hash> # vX.Y.Z
    with:
      paths: src tests          # files or folders, separated by spaces
```

`tools/nph_check.py` runs `nph --check` on every `.nim` and `.nims` file under
the paths and writes one JUnit test case per file; the verdict is read from the
JUnit XML. The required check is named `<the job above> / nph`. A file that nph
would change is formatted with `nph FILE`: nothing is skipped. This is the check
behind the OpenSSF criterion `coding_standards_enforced` of the Nim projects.

Run: the tests of `tools/nph_check.py` with a fake `nph`. Not run on this
machine: the real nph (the CI job `nph` of this repository is its first run,
including the option `--check`, which is taken from nph's own help and not yet
confirmed by a run here), and nph on any project's code, where a first
formatting commit may be needed.

## nim-analyzer (Nim projects)

*Since v0.1.3.*

Every Nim project runs the owner's analyser on its own code, on each pull request
and on the default branch. `nim-analyzer.yml` runs the image
`ghcr.io/zystem/nim-analyzer` (pinned by digest in
[`tools/nim_analyzer.py`](tools/nim_analyzer.py), so a project takes a new
analyser with a new `zystem/ci`) and does not change a rule: a finding is mended
in the code, `--fail-level` is not an input, and the compiler options that are
accepted are `-d:X`, `--define:X` and `--path:DIR` only.

```yaml
jobs:
  nim-analyzer:
    permissions:
      contents: read
      security-events: write
    uses: zystem/ci/.github/workflows/nim-analyzer.yml@<hash> # vX.Y.Z
    with:
      project: src/myproject.nim            # files separated by spaces
      # deps-script: tools/analyzer_deps.py # puts each nimble package into its own folder under $NIM_ANALYZER_DEPS
      # nimble-deps: true # or: nimble install --depsOnly in the Nim image of the first FROM line of the Dockerfile (nim-image: name@sha256:... if there is none); not together with deps-script
      # args: -d:ssl
```

The required check is named `<the job above> / nim-analyzer`. The result is the
SARIF in code scanning, the artifact `nim-analyzer` (SARIF and JUnit XML), and a
verdict read from the JUnit XML: a result file that is missing, cut, or empty
fails the job even when the exit code is 0. Exit code 1 is findings, 2 is an
incomplete analysis (the project does not compile with the Nim 2.4.2 of the
image: the job fails, nothing is dropped in silence), 3 is an internal error.

Not run: the workflow itself (CI of this repository runs `tools/nim_analyzer.py`
on a fixture with the real image, but not the workflow, which asks for
`security-events: write`); `deps-script` with real packages; the SARIF upload of
more than one project file; a pull request of a fork or of Dependabot, whose
token cannot write security events (use `upload-sarif: false`).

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

For `release-program.yml` the input `sums-name` (default `SHA256SUMS`) renames
the checksum file, and its bundle becomes `<sums-name>.sigstore.json`. With
`sums-name: SHA256SUMS-1.2.3` the two commands above read
`--bundle SHA256SUMS-1.2.3.sigstore.json … SHA256SUMS-1.2.3` and
`sha256sum -c SHA256SUMS-1.2.3`. Not run on a real release yet.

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
