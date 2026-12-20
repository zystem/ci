#!/usr/bin/env python3
"""Checks that every `uses:` of the workflows is pinned by a full commit hash.

Allowed: `owner/repo[/path]@<40 hex>` (with a `# vX.Y.Z` comment for
Dependabot), a local `./path`, and `docker://image@sha256:<64 hex>`.

usage: check_pins.py FILE_OR_DIR...   exit 0 when every `uses:` is pinned
                                      (a folder: every *.yml and *.yaml in it)
"""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

USES = re.compile(r"^\s*(?:-\s+)?uses:\s*['\"]?([^\s'\"#]+)['\"]?\s*(#.*)?$")
PINNED = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}$")
DOCKER = re.compile(r"^docker://[^@\s]+@sha256:[0-9a-f]{64}$")


def problems(name, text):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        m = USES.match(line)
        if not m:
            continue
        ref, comment = m.group(1), m.group(2)
        if ref.startswith("./"):
            continue
        if DOCKER.match(ref):
            continue
        if not PINNED.match(ref):
            out.append("%s:%d: not pinned by a commit hash: %s" % (name, n, ref))
        elif not comment:
            out.append("%s:%d: no `# vX.Y.Z` comment after the hash: %s" % (name, n, ref))
    return out


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    names = []
    for arg in argv:
        d = Path(arg)
        names += sorted(str(f) for f in d.iterdir() if f.suffix in (".yml", ".yaml")) if d.is_dir() else [arg]
    found = []
    count = 0
    for name in names:
        text = Path(name).read_text(encoding="utf-8")
        count += sum(1 for line in text.splitlines() if USES.match(line))
        found += problems(name, text)
    for p in found:
        print("FAIL: " + p, file=sys.stderr)
    print("%d `uses:` in %d file(s), %d not pinned" % (count, len(names), len(found)))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
