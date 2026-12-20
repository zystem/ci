#!/usr/bin/env python3
"""The key of the fuzz cache: PREFIX-<sha256 of the lock files>.

  cache_key.py --root src --dir WORKING_DIRECTORY --files "go.sum" --prefix fuzz-go-Linux

--dir may be ".", "./x" or "x/" (it is normalized) but must stay inside --root.
--files are glob patterns relative to --dir, separated by spaces; every match
is hashed, by its path and its bytes, in sorted order. No match gives the key
PREFIX-none (a cache keyed on nothing, as hashFiles gives an empty string).
The key goes to $GITHUB_OUTPUT as `key` (printed when it is not set).
"""
import argparse
import hashlib
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True


class Fail(Exception):
    pass


def inside(root, rel):
    root = Path(root).resolve()
    if rel.startswith("-") or Path(rel).is_absolute():
        raise Fail("not a relative path: %r" % rel)
    p = (root / rel).resolve()
    if p != root and root not in p.parents:
        raise Fail("%s is outside the repository" % rel)
    return root, p


def matches(root, directory, patterns):
    root, base = inside(root, directory)
    found = set()
    for pattern in patterns.split():
        if pattern.startswith("-") or Path(pattern).is_absolute() or ".." in Path(pattern).parts:
            raise Fail("not a pattern inside the folder: %r" % pattern)
        for p in base.glob(pattern):
            if p.is_file() and root in p.resolve().parents:
                found.add(p)
    return root, sorted(found)


def key(root, directory, patterns, prefix):
    root, files = matches(root, directory, patterns)
    if not files:
        return prefix + "-none", files
    h = hashlib.sha256()
    for f in files:
        h.update(str(f.relative_to(root)).encode() + b"\0")
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return prefix + "-" + h.hexdigest(), files


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--dir", default=".")
    ap.add_argument("--files", required=True)
    ap.add_argument("--prefix", required=True)
    a = ap.parse_args(argv)
    try:
        k, files = key(a.root, a.dir, a.files, a.prefix)
    except (Fail, OSError) as e:
        print("FAIL: %s" % e, file=sys.stderr)
        return 1
    for f in files:
        print("keyed on %s" % f)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("key=%s\n" % k)
    print("key=%s" % k)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
