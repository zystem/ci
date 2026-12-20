# Changelog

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
