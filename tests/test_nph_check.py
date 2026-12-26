import contextlib
import hashlib
import io
import os
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import nph_check as nc

# a fake nph: a file that holds the word "ugly" is "not formatted" (exit 1, a diff on standard output)
FAKE_NPH = """#!/usr/bin/env python3
import sys
a = sys.argv[1:]
assert a[0] == "--check", a
if "ugly" in open(a[1]).read():
    print("diff of", a[1])
    sys.exit(1)
"""


def quiet(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*args)


class Check(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.src = self.root / "src"
        (self.src / "src/sub").mkdir(parents=True)
        (self.src / "src/a.nim").write_text("echo 1\n")
        (self.src / "src/sub/b.nims").write_text("echo 2\n")
        (self.src / "src/notes.txt").write_text("ugly\n")      # not a Nim file: not looked at
        self.tools = self.root / "tools"
        self.tools.mkdir()
        (self.tools / "nph").write_text(FAKE_NPH)
        (self.tools / "nph").chmod(0o755)
        self.junit = self.root / "out/nph.xml"

    def check(self, paths="src"):
        return quiet(nc.main, ["check", "--src=" + str(self.src), "--paths=" + paths,
                               "--tools=" + str(self.tools), "--junit=" + str(self.junit)])

    def cases(self):
        suite = ET.parse(self.junit).getroot()
        return {c.get("name"): c.find("failure") is not None for c in suite.iter("testcase")}

    def test_formatted_files_pass(self):
        self.assertEqual(self.check(), 0)
        self.assertEqual(self.cases(), {"src/a.nim": False, "src/sub/b.nims": False})

    def test_an_unformatted_file_fails_and_is_named(self):
        (self.src / "src/a.nim").write_text("ugly\n")
        self.assertEqual(self.check(), 1)
        self.assertEqual(self.cases(), {"src/a.nim": True, "src/sub/b.nims": False})
        self.assertIn("diff of", ET.parse(self.junit).getroot().find(".//failure").text)

    def test_a_file_path_and_two_paths(self):
        (self.src / "other.nim").write_text("echo 3\n")
        self.assertEqual(self.check("src/a.nim other.nim"), 0)
        self.assertEqual(sorted(self.cases()), ["other.nim", "src/a.nim"])

    def test_bad_paths(self):
        for p in ("../x", "/etc", "-x", "nope", "", "src/notes.txt"):
            self.assertEqual(self.check(p), 1, p)

    def test_no_nph_is_a_failure(self):
        (self.tools / "nph").unlink()
        self.assertEqual(self.check(), 1)


class Tools(unittest.TestCase):
    def test_pin_is_https_sha256(self):
        self.assertTrue(nc.NPH_URL.startswith("https://"))
        self.assertRegex(nc.NPH_SHA256, r"^[0-9a-f]{64}$")

    def test_fetch_checks_the_hash(self):
        with tempfile.TemporaryDirectory() as d:
            data = b"x"
            opener = lambda url, timeout=0: io.BytesIO(data)
            nc.fetch("https://x/y", hashlib.sha256(data).hexdigest(), Path(d) / "t", opener)
            self.assertEqual((Path(d) / "t").read_bytes(), data)
            with self.assertRaises(nc.Fail):
                nc.fetch("https://x/y", "0" * 64, Path(d) / "u", opener)
            self.assertFalse((Path(d) / "u").exists() or (Path(d) / "u.part").exists())
            with self.assertRaises(nc.Fail):
                nc.fetch("http://x/y", "0" * 64, Path(d) / "v", opener)

    def test_tools_extracts_nph(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            body = b"#!/bin/sh\n"
            info = tarfile.TarInfo("bin/nph")
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
        data = buf.getvalue()
        old = (nc.NPH_SHA256, nc.fetch)
        nc.NPH_SHA256 = hashlib.sha256(data).hexdigest()
        nc.fetch = lambda u, w, d: old[1](u, w, d, lambda url, timeout=0: io.BytesIO(data))
        self.addCleanup(lambda: (setattr(nc, "NPH_SHA256", old[0]), setattr(nc, "fetch", old[1])))
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(quiet(nc.main, ["tools", "--dir=" + d]), 0)
            self.assertTrue(os.access(Path(d) / "nph", os.X_OK))
            self.assertFalse((Path(d) / "nph.tar.gz").exists())


if __name__ == "__main__":
    unittest.main()
