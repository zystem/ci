#!/usr/bin/env python3
"""Runs actionlint and decides from its JSON output.

actionlint v1.7.12 (the latest release on 2026-12-20) does not know the job
context properties that GitHub added on 2026-09-03 for reusable workflows
(job.workflow_repository, job.workflow_sha, job.workflow_ref,
job.workflow_file_path), so it reports each use as an unknown property. This
script drops exactly those reports, says how many it dropped, and fails on
every other report. Remove the filter when actionlint knows the properties.

usage: actionlint.py -- ACTIONLINT_COMMAND...
       (for example: actionlint.py -- go run github.com/rhysd/actionlint/cmd/actionlint@v1.7.12)
"""
import json
import re
import subprocess
import sys

sys.dont_write_bytecode = True

KNOWN_NOISE = re.compile(
    r'^property "workflow_(repository|sha|ref|file_path)" is not defined in object type \{check_run_id: ')


def split(errors):
    """(kept, dropped): dropped are only the unknown-property reports of the new job properties."""
    kept, dropped = [], []
    for e in errors:
        if e.get("kind") == "expression" and KNOWN_NOISE.match(e.get("message", "")):
            dropped.append(e)
        else:
            kept.append(e)
    return kept, dropped


def main(argv):
    if len(argv) < 2 or argv[0] != "--":
        print(__doc__, file=sys.stderr)
        return 2
    p = subprocess.run(argv[1:] + ["-format", "{{json .}}"], capture_output=True, text=True, check=False)
    if p.returncode not in (0, 1):
        sys.stderr.write(p.stderr)
        print("FAIL: actionlint exited with %d" % p.returncode, file=sys.stderr)
        return 1
    try:
        errors = json.loads(p.stdout or "[]")
    except json.JSONDecodeError as e:
        sys.stderr.write(p.stdout + p.stderr)
        print("FAIL: the output of actionlint is not JSON: %s" % e, file=sys.stderr)
        return 1
    if p.returncode == 1 and not errors:
        sys.stderr.write(p.stderr)
        print("FAIL: actionlint failed without reports", file=sys.stderr)
        return 1
    kept, dropped = split(errors)
    for e in kept:
        print("%s:%s:%s: %s [%s]" % (e.get("filepath"), e.get("line"), e.get("column"), e.get("message"), e.get("kind")))
    print("actionlint: %d report(s); %d dropped as the known job.workflow_* noise; %d left"
          % (len(errors), len(dropped), len(kept)))
    return 1 if kept else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
