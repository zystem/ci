#!/usr/bin/env python3
"""Checks that the Nim files of a project are formatted by nph (the code style of the Nim projects).

Used by nph.yml. nph is started with an argument list, never through a shell.

  tools   download the pinned nph into a folder, checked against its SHA-256
  check   run `nph --check` on every .nim and .nims file under the given paths,
          one JUnit XML test case per file; exit 0 only when every file is
          formatted and the XML is written

No option leaves a file or a rule out: the paths are the scope of the check, and a
file that nph would change is formatted (`nph FILE`), not skipped.
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True

NPH_VERSION = "v0.7.0"
NPH_URL = "https://github.com/arnetheduck/nph/releases/download/%s/nph-linux_x64.tar.gz" % NPH_VERSION
NPH_SHA256 = "1a01337e704e18471cf5d584547ff82ce92cb54df1e44b25c5027c73cc67479f"
SUFFIXES = (".nim", ".nims")
MAX_DOWNLOAD = 100 * 1024 * 1024


class Fail(Exception):
    pass


def fetch(url, want, dest, opener=urllib.request.urlopen):
    """Downloads url to dest; the file stays only when its SHA-256 is `want`."""
    if not url.startswith("https://"):
        raise Fail("%s is not an https URL" % url)
    dest = Path(dest)
    tmp = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    size = 0
    with opener(url, timeout=300) as r, open(tmp, "wb") as f:
        for block in iter(lambda: r.read(1 << 20), b""):
            size += len(block)
            if size > MAX_DOWNLOAD:
                tmp.unlink()
                raise Fail("%s is larger than %d bytes" % (url, MAX_DOWNLOAD))
            h.update(block)
            f.write(block)
    if h.hexdigest() != want:
        tmp.unlink()
        raise Fail("%s has SHA-256 %s, pinned %s" % (url, h.hexdigest(), want))
    os.replace(tmp, dest)


def cmd_tools(a):
    out = Path(a.dir)
    out.mkdir(parents=True, exist_ok=True)
    tgz = out / "nph.tar.gz"
    fetch(NPH_URL, NPH_SHA256, tgz)
    with tarfile.open(tgz) as t:
        member = next((m for m in t.getmembers() if m.isfile() and Path(m.name).name == "nph"), None)
        if member is None:
            raise Fail("the archive of nph holds no file named nph")
        with t.extractfile(member) as src, open(out / "nph", "wb") as dst:
            shutil.copyfileobj(src, dst)
    tgz.unlink()
    (out / "nph").chmod(0o755)
    print("nph %s" % NPH_VERSION)
    return 0


def nim_files(src, paths):
    """The files to check: each path is a file or a folder inside the checkout."""
    root = Path(src).resolve()
    files = []
    for rel in paths.split():
        if rel.startswith("-") or Path(rel).is_absolute():
            raise Fail("path must be inside the repository: %r" % rel)
        p = (root / rel).resolve()
        if p != root and root not in p.parents:
            raise Fail("path is outside the repository: %r" % rel)
        if p.is_file():
            found = [p] if p.suffix in SUFFIXES else []
        elif p.is_dir():
            found = sorted(q for q in p.rglob("*") if q.is_file() and q.suffix in SUFFIXES and ".git" not in q.parts)
        else:
            raise Fail("%s does not exist" % rel)
        for q in found:
            if q not in files:
                files.append(q)
    if not files:
        raise Fail("no .nim or .nims file under: %s" % paths)
    return [(f, str(f.relative_to(root))) for f in files]


def write_junit(path, results):
    """results: [(name, ok, text)]; one test case for each file."""
    failures = sum(1 for _, ok, _ in results if not ok)
    suite = ET.Element("testsuite", name="nph", tests=str(len(results)), failures=str(failures), errors="0")
    for name, ok, text in results:
        case = ET.SubElement(suite, "testcase", classname="nph", name=name)
        if not ok:
            ET.SubElement(case, "failure", message="not formatted by nph (run nph on the file)").text = text
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)


def cmd_check(a):
    nph = Path(a.tools) / "nph"
    if not nph.is_file():
        raise Fail("%s does not exist: run `tools` first" % nph)
    results = []
    for path, name in nim_files(a.src, a.paths):
        print("+ nph --check %s" % name, flush=True)
        # the path is absolute, so it cannot look like an option
        p = subprocess.run([str(nph), "--check", str(path)], capture_output=True, text=True, check=False, cwd=a.src)
        text = (p.stdout + p.stderr).strip()
        results.append((name, p.returncode == 0, text))
        if p.returncode != 0:
            print("NOT FORMATTED: %s\n%s" % (name, text), file=sys.stderr)
    write_junit(a.junit, results)
    bad = [n for n, ok, _ in results if not ok]
    print("%d files checked, %d not formatted" % (len(results), len(bad)))
    return 1 if bad else 0


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tools", help="download the pinned nph")
    t.add_argument("--dir", required=True)
    t.set_defaults(func=cmd_tools)
    c = sub.add_parser("check", help="check the files")
    c.add_argument("--src", required=True, help="the checkout")
    c.add_argument("--paths", required=True, help="files or folders relative to --src, separated by spaces")
    c.add_argument("--tools", required=True, help="the folder made by `tools`")
    c.add_argument("--junit", required=True, help="the JUnit XML file")
    c.set_defaults(func=cmd_check)
    return p


def main(argv):
    a = parser().parse_args(argv)
    try:
        return a.func(a)
    except (Fail, OSError, ValueError, tarfile.TarError) as e:
        print("FAIL: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
