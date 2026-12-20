import tempfile
import unittest
from pathlib import Path

import cache_key


class CacheKey(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "src"
        (self.root / "sub").mkdir(parents=True)
        (self.root / "go.sum").write_text("a\n")
        (self.root / "sub" / "go.sum").write_text("b\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_dot_and_spellings_of_a_folder(self):
        k1, f1 = cache_key.key(self.root, ".", "go.sum", "p")
        k2, _ = cache_key.key(self.root, "./", "go.sum", "p")
        self.assertEqual(k1, k2)
        self.assertEqual([f.name for f in f1], ["go.sum"])
        s1, _ = cache_key.key(self.root, "sub", "go.sum", "p")
        for spelling in ("./sub", "sub/", "./sub/"):
            self.assertEqual(cache_key.key(self.root, spelling, "go.sum", "p")[0], s1)
        self.assertNotEqual(k1, s1)

    def test_key_follows_the_bytes(self):
        k1, _ = cache_key.key(self.root, ".", "go.sum", "p")
        (self.root / "go.sum").write_text("changed\n")
        self.assertNotEqual(cache_key.key(self.root, ".", "go.sum", "p")[0], k1)

    def test_glob_and_several_patterns(self):
        _, files = cache_key.key(self.root, ".", "go.sum **/go.sum", "p")
        self.assertEqual(len(files), 2)

    def test_no_match(self):
        self.assertEqual(cache_key.key(self.root, ".", "nimble.lock", "p"), ("p-none", []))

    def test_outside_refused(self):
        for d, pat in (("..", "go.sum"), ("/etc", "go.sum"), ("-x", "go.sum"), (".", "../go.sum"), (".", "-x")):
            with self.assertRaises(cache_key.Fail):
                cache_key.key(self.root, d, pat, "p")

    def test_main_writes_output(self):
        import os
        out = Path(self.tmp.name) / "out"
        os.environ["GITHUB_OUTPUT"] = str(out)
        try:
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cache_key.main(["--root", str(self.root), "--dir", ".", "--files", "go.sum",
                                                 "--prefix", "fuzz-go-Linux"]), 0)
        finally:
            del os.environ["GITHUB_OUTPUT"]
        self.assertTrue(out.read_text().startswith("key=fuzz-go-Linux-"))
