#!/usr/bin/env python3
"""The fuzz entry point of the fixture module (the contract of every repository):

  python3 -I tools/fuzz.py --seconds N --corpus DIR --crashes DIR --cache DIR --junit FILE

It replays the seeds and testdata/fuzz (`go test -run ^Fuzz`), then fuzzes each
FuzzXxx target for its share of N seconds. GOCACHE and GOMODCACHE are under
--cache (which may be wiped at any time); the fuzz corpus of each target,
$GOCACHE/fuzz/<package>/<target>, is copied from --corpus/<target> before the
run and back after it, so --corpus holds the corpus only. A new failing input
that go test saved under testdata/fuzz is moved to --crashes/<target>/. The JUnit file has one test
case per target with the properties seconds_requested, seconds_measured,
execs and corpus_files. Exit 0 only when no target failed and each measured
at least 90 % of its seconds.

This is the small fixture used by the CI of zystem/ci; a real repository's
script is its own.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True
FUZZ_FUNC = re.compile(r"^func\s+(Fuzz\w*)\s*\(\s*\w+\s+\*testing\.F\s*\)", re.MULTILINE)
EXECS = re.compile(r"execs: (\d+)")
MODULE = re.compile(r"^module\s+(\S+)", re.MULTILINE)


def targets():
    found = []
    for f in sorted(Path(".").glob("*_test.go")):
        found += FUZZ_FUNC.findall(f.read_text(encoding="utf-8"))
    return found


def files_in(d):
    return {p for p in Path(d).rglob("*") if p.is_file()} if Path(d).is_dir() else set()


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, required=True)
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--crashes", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--junit", required=True)
    a = ap.parse_args(argv)
    names = targets()
    if not names or a.seconds < len(names):
        print("no targets, or fewer seconds than targets", file=sys.stderr)
        return 2
    share = a.seconds // len(names)
    cache = Path(a.cache).resolve()
    env = dict(os.environ, GOCACHE=str(cache / "go-build"), GOMODCACHE=str(cache / "mod"), GOFLAGS="-mod=mod")
    module = MODULE.search(Path("go.mod").read_text(encoding="utf-8")).group(1)
    suite = ET.Element("testsuite", name="fuzz", tests=str(len(names)))
    failures = 0
    replay = subprocess.run(["go", "test", "-count=1", "-run", "^Fuzz", "./..."], env=env, check=False)
    for name in names:
        case = ET.SubElement(suite, "testcase", classname="fuzz", name=name)
        corpus = Path(a.corpus).resolve() / name
        corpus.mkdir(parents=True, exist_ok=True)
        work = cache / "go-build" / "fuzz" / module / name
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(corpus, work)
        saved = Path("testdata/fuzz") / name
        before = files_in(saved)
        start = time.monotonic()
        p = subprocess.run(["go", "test", "-count=1", "-run", "^$", "-fuzz", "^%s$" % name,
                            "-fuzztime", "%ds" % share, "."],
                           env=env, capture_output=True, text=True, check=False)
        measured = time.monotonic() - start
        shutil.rmtree(corpus)
        shutil.copytree(work, corpus)
        sys.stdout.write(p.stdout)
        sys.stderr.write(p.stderr)
        execs = max([int(x) for x in EXECS.findall(p.stdout + p.stderr)] or [0])
        for new in sorted(files_in(saved) - before):
            dest = Path(a.crashes) / name
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(new), dest / new.name)
        props = ET.SubElement(case, "properties")
        for k, v in (("seconds_requested", share), ("seconds_measured", "%.1f" % measured),
                     ("execs", execs), ("corpus_files", len(files_in(corpus)))):
            ET.SubElement(props, "property", name=k, value=str(v))
        if p.returncode != 0 or replay.returncode != 0 or measured < 0.9 * share:
            failures += 1
            ET.SubElement(case, "failure", message="go test -fuzz failed, or the replay failed, or it ran short")
    suite.set("failures", str(failures))
    Path(a.junit).parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(suite).write(a.junit, encoding="utf-8", xml_declaration=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
