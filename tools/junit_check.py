#!/usr/bin/env python3
"""Reads the JUnit XML files of a test run and decides from them.

The exit code of the test run is the first verdict; this is the second: a
result file that is missing, not well-formed (a cut file), or holds no tests
is a failure even when the exit code was 0 (a test that leaves the process
early ends with 0). A test case with <failure>, <error> or <skipped> fails.

With --fuzz the files are those of `tools/fuzz.py --junit` (one test case for
each target): each case must also carry the properties seconds_requested and
seconds_measured, and must have measured at least 90 % of its seconds.

usage: junit_check.py [--fuzz] DIR [NAME ...]   NAME: a result file that must exist (without .xml)
"""
import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True
MEASURED_SHARE = 0.9


def properties(case):
    return {p.get("name"): p.get("value") for p in case.iter("property")}


def fuzz_problems(path, case):
    name = "%s: %s" % (path.name, case.get("name"))
    props = properties(case)
    try:
        requested = float(props["seconds_requested"])
        measured = float(props["seconds_measured"])
    except (KeyError, TypeError, ValueError):
        return ["%s has no numeric seconds_requested and seconds_measured" % name]
    if measured < MEASURED_SHARE * requested:
        return ["%s ran %.1f s of %.1f s (less than 90 %%)" % (name, measured, requested)]
    return []


def check(directory, required, fuzz=False):
    """Returns (problems, total, failed)."""
    directory = Path(directory)
    problems = []
    for name in required:
        if not (directory / (name + ".xml")).is_file():
            problems.append("missing result file: %s.xml" % name)
    files = sorted(directory.glob("*.xml"))
    if not files:
        problems.append("no *.xml in %s" % directory)
    total = failed = 0
    for path in files:
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError as e:
            problems.append("%s is not well-formed: %s" % (path.name, e))
            continue
        cases = list(root.iter("testcase"))
        suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
        n = max(len(cases), sum(int(s.get("tests", 0)) for s in suites))
        by_attr = sum(int(s.get("failures", 0)) + int(s.get("errors", 0)) for s in suites)
        by_case = sum(1 for c in cases if c.find("failure") is not None or c.find("error") is not None
                      or c.find("skipped") is not None)
        bad = max(by_attr, by_case)
        print("%-40s %4d tests %3d failed" % (path.name, n, bad))
        if n == 0:
            problems.append("%s holds no tests" % path.name)
        if fuzz:
            for c in cases:
                problems += fuzz_problems(path, c)
        total += n
        failed += bad
    if failed:
        problems.append("%d test(s) failed" % failed)
    return problems, total, failed


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fuzz", action="store_true")
    ap.add_argument("dir")
    ap.add_argument("names", nargs="*")
    a = ap.parse_args(argv)
    problems, total, failed = check(a.dir, a.names, a.fuzz)
    print("total %d tests, %d failed" % (total, failed))
    for p in problems:
        print("FAIL: " + p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
