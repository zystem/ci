# Contributing

- Every commit has a `Signed-off-by:` line (`git commit -s`): the
  [Developer Certificate of Origin](https://developercertificate.org/). The
  `dco` job checks it.
- Every action is pinned by its full commit hash with a `# vX.Y.Z` comment;
  `tools/check_pins.py` fails CI otherwise.
- A step is one program with its arguments. Logic goes into a Python helper in
  `tools/`, run with `python3 -I`, with tests in `tests/`.
- Run the checks before a pull request:

```
python3 -I tools/run_tests.py --junit build/junit/tools.xml
python3 -I tools/junit_check.py build/junit tools
python3 -I tools/check_pins.py .github/workflows .github/dependabot.yml
python3 -I tools/actionlint.py -- go run github.com/rhysd/actionlint/cmd/actionlint@v1.7.12
```

- A change of a workflow's inputs, permissions or outputs is a change for
  every caller: say it in [CHANGELOG.md](CHANGELOG.md) and in the comment at
  the top of the workflow.
