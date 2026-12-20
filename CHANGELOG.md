# Changelog

## 0.1.0

- The first workflows: `scorecard.yml`, `dco.yml`, `go-checks.yml`,
  `fuzz-pr-go.yml`, `fuzz-pr-libfuzzer.yml`, `release-library.yml`,
  `release-program.yml`, `release-go.yml`.
- The CI of the repository: actionlint (through `tools/actionlint.py`), the
  pin check, the tests of the helpers (JUnit XML), and the reusable workflows
  called on the fixture module `testdata/gomod`.
