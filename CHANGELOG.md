# Changelog

## Unreleased

- `nim-analyzer.yml`, `nimble-deps`: the Nim image for `nimble install --depsOnly`
  is now one image of nim-pkg pinned by digest in `tools/nim_analyzer.py`
  (`NIM_IMAGE`, `ghcr.io/zystem/nim:2.4.4-alpine`), the same for every project. The
  reading of the first `FROM` line of the project's Dockerfile, which 0.1.7 added,
  is removed: a project without a Dockerfile (ringstore, kubik, nim-promlite) needed
  a second record of a Nim version for it. `nim-image` stays as an override.
  The image only resolves and fetches packages; the analysis still uses the Nim of
  the analyser's own image. The packages are those the `.nimble` file pins: a `>=`
  takes the newest version of the day. The same run with this image (alpine, Nim 2.4.4)
  was used for the comparison with the scripts of kubik, ringstore, nim-hsm and
  nim-promlite on 2027-01-02; not run on GitHub by a caller.

## 0.1.7

- `nim-analyzer.yml`: new inputs `nimble-deps` (default false) and `nim-image`.
  With `nimble-deps: true` the packages are installed by `nimble install
  --depsOnly` in the Nim image of the project (the first `FROM` line of its
  Dockerfile, pinned by digest, so Renovate moves it; `nim-image` gives one
  when there is no Dockerfile), with a copy of its one `.nimble` file, so no
  `deps-script` is needed. A script and `nimble-deps` together are refused.
  Run for real on 2026-12-31 only through `tools/nim_analyzer.py deps` on the
  checkout of imagepin (six packages); not run on GitHub by a caller, and the
  analyser itself was not run on the folders nimble makes (packages with a
  `src/` folder, such as bearssl_tls, may need the layout of the header of the
  workflow).
- New `dependency-review.yml`: the dependency review that blobgate, godepot,
  hsmgate, nim-analyzer, nim-bearssl-tls and nim-globmatch each kept as a copy.
  Inputs `fail-on-severity` (default high) and `allow-licenses` (default: not
  checked); the caller grants `contents: read` only (the copies of blobgate and
  hsmgate also wrote a summary comment, which needs `pull-requests: write`; the
  shared one does not). The repository of the caller needs the dependency graph
  switched on (Settings, Advanced Security), or the job fails with "Forbidden"
  (seen on this repository on 2026-12-31, mended by switching it on). Not run on
  GitHub by a caller yet, only on this repository's own pull request.

## 0.1.6

- `nim-analyzer.yml`: a `project` with several files works. Each SARIF is
  uploaded by its own step with the category `<category>-<index>` (0, 1, ...;
  at most 4 files: `tools/nim_analyzer.py` refuses more); one file keeps the
  category as given, so existing alerts stay. Before, two files failed at
  "SARIF to code scanning" ("multiple SARIF runs with the same category").
  New input `artifact-name` (default `nim-analyzer`): a second call in one
  workflow run needs its own name, or the artifact upload fails. Found by the
  nimgrpc session on 2026-12-29 (run 52619448177). Not run on GitHub with two files before the tag.
- `nim-analyzer.yml`: the header says how a package with a `src/` folder is laid out
  under `$NIM_ANALYZER_DEPS` (found by the nim-hsm session on bearssl_tls: with
  the package as cloned the run exits 2). Comment only; no change of behaviour.

## 0.1.5

- `nim-analyzer.yml`, `tools/nim_analyzer.py`: nim-analyzer 0.3.2 (the image,
  pinned by digest; was 0.3.1). In 0.3.2 the rule NA006 is a note, not a
  warning, when the path comes only from `paramStr`, `commandLineParams`,
  `getEnv` or `envPairs`. With the default fail level 0.3.1 failed
  nim-kubeclient (5), imagepin (1) and k8s-image-availability-exporter (2) on
  such paths; 0.3.2 does not (as run by the nim-analyzer session on 2026-12-27
  and 2026-12-28 on 10 Nim projects; not run here on a real project). Inputs,
  outputs and exit codes are the same. A project that pinned v0.1.4 gets 0.3.1;
  take v0.1.5.

## 0.1.4

A new nim-analyzer image and one new optional input. Callers keep working
without change.

- `nim-analyzer.yml`, `tools/nim_analyzer.py`: nim-analyzer 0.3.1 (the image,
  pinned by digest; was 0.2.0). 0.3.1 fixes a false positive of NA007 (a digest
  of public data). 0.3.0 and later add the rule NA014 (unchecked result), so a
  project that takes this version may get new findings; they are mended in the
  code, never switched off. The inputs and the way the tool runs are the same.
- `release-program.yml`, `tools/release.py`: the input `sums-name` (default `SHA256SUMS`, so no caller changes) names the signed checksum file; its bundle is `<sums-name>.sigstore.json`. Asked by BearSSL so that every release asset has the version in its name (OpenSSF `OSPS-BR-02.02`). Allowed: letters, digits, `.`, `_`, `-`. `release-go.yml` keeps `SHA256SUMS`.

- `docs/allowed_signers`: the SSH key of the second maintainer (Juliesergienko),
  principal `*`, `namespaces="git"`, so a tag signed by her passes `git tag -v`.
  Checked with a throwaway key (a listed key passes, an unlisted one gives
  `No principal matched.`); not run with her own key, no tag has been signed
  with it yet.

## 0.1.3

New reusable workflows, and packages in `release-go.yml`. Callers keep working
without change: every new input is off or empty by default.

- `nph.yml` and `tools/nph_check.py`: the Nim files under the given `paths` must
  be formatted by nph v0.7.0 (linux x64, pinned by SHA-256); one JUnit test case
  per file, the verdict read from the JUnit XML, no input that skips a file.
- `nim-analyzer.yml` and `tools/nim_analyzer.py`: nim-analyzer 0.2.0 (the image,
  pinned by digest) on the project files of a Nim project; SARIF to code
  scanning, JUnit XML and SARIF as the artifact `nim-analyzer`, the verdict read
  from the JUnit XML. Inputs `project`, `deps-script`, `args` (`-d:`,
  `--define:`, `--path:` only), `category`, `upload-sarif`. No input switches a
  rule or the fail level. The job needs `security-events: write`.
- `release-go.yml`, `tools/package.py`: the input `packages` (`deb`, `rpm`,
  `appimage`, separated by spaces; default empty) makes the packages of the
  linux/amd64 and linux/arm64 binaries from the same bytes as the archive, twice
  (the two runs must be the same bytes), and attests, lists and verifies them
  like the other files. The inputs `nfpm-config` (default `packaging/nfpm.yaml`)
  and `appimage-dir` (default `packaging/appimage`). nfpm 2.49.2, appimagetool
  1.9.1 and the AppImage runtime 20251108 are pinned by SHA-256.
- `scorecard.yml`: `github/codeql-action/upload-sarif` 4.39.7 (was 4.39.6).
- The CI of this repository runs the new tools for real: the fixture
  `testdata/gomod` is packed and run (`packages`), `testdata/nim` is checked by
  nph and by nim-analyzer.

## 0.1.2

- `fuzz-pr-libfuzzer.yml`: sets `vm.mmap_rnd_bits` to 28 on the runner before
  the fuzz run (the contract's `tools/fuzz.py` stops above 28; a GitHub runner
  has 32, and in Docker the host's value counts).
- `fuzz-pr-go.yml`, `fuzz-pr-libfuzzer.yml`: the cache key is made by
  `tools/cache_key.py` instead of `hashFiles()`. v0.1.1 failed with
  `cache: true` and the default `working-directory: "."` (hashFiles refused
  `src/./go.sum`). `cache-key-files` are glob patterns separated by spaces.
- `go-checks.yml`: the input `fetch-depth` (default 1) of the golangci-lint
  job's checkout; 0 gives the whole history, which `new-from-rev` in
  `.golangci.yml` needs.
- `scorecard.yml`: the JSON result with every check (score and reason) is kept
  with the SARIF in the artifact `scorecard-results` (30 days); it was
  `scorecard-sarif`, SARIF only.
- Release tags may have a fourth number, `vX.Y.Z.W` (nim-bearssl); the
  caller's tag trigger must list that pattern too.
- `release-program.yml`: the input `sbom-post` (default empty) runs a Python
  script of the caller's repository on the SPDX SBOM before it is attested,
  for what syft cannot find (vendored code); the SBOM must stay SPDX.

## 0.1.1

- `fuzz-pr-go.yml`, `fuzz-pr-libfuzzer.yml`: the input `cache` (default
  false) passes `--cache DIR` to `tools/fuzz.py`, a folder kept with
  actions/cache and keyed on `cache-key-files` (default `go.sum`,
  `nimble.lock`). Set it only when the repository's script knows the flag.
- `release-go.yml`: the inputs `cyclonedx` and `openvex` (default false) also
  make and publish `<name>.cdx.json` (cyclonedx-gomod `mod -json -licenses`,
  attested as a second SBOM and verified) and `<name>.openvex.json`
  (govulncheck `-format openvex`); both go into `SHA256SUMS`. The tool
  versions are the inputs `cyclonedx-gomod-version` (v1.12.0) and
  `govulncheck-version` (v1.10.0).

## 0.1.0

- The first workflows: `scorecard.yml`, `dco.yml`, `go-checks.yml`,
  `fuzz-pr-go.yml`, `fuzz-pr-libfuzzer.yml`, `release-library.yml`,
  `release-program.yml`, `release-go.yml`.
- The CI of the repository: actionlint (through `tools/actionlint.py`), the
  pin check, the tests of the helpers (JUnit XML), and the reusable workflows
  called on the fixture module `testdata/gomod`.
