import contextlib
import io
import os
import unittest

import dco
from helpers import Repo


class Unsigned(unittest.TestCase):
    def test_signed_unsigned_and_bots(self):
        commits = [
            ("a" * 40, "Ann", "fix\n\nSigned-off-by: Ann <ann@example.org>\n"),
            ("b" * 40, "Bob", "no sign-off\n"),
            ("c" * 40, "dependabot[bot]", "bump\n"),
            ("d" * 40, "Eve", "fake\n\nSigned-off-by: Eve\n"),
            ("e" * 40, "Joe", "quoted\n\n  Signed-off-by: Joe <joe@example.org>\n"),
        ]
        self.assertEqual(dco.unsigned(commits), ["b" * 40, "d" * 40, "e" * 40])

    def test_parse_log(self):
        out = "%s\0Ann\0msg one\n\nbody\0\x01\n%s\0Bob\0two\0\x01\n" % ("a" * 40, "b" * 40)
        self.assertEqual(dco.parse_log(out), [("a" * 40, "Ann", "msg one\n\nbody"), ("b" * 40, "Bob", "two")])


class Main(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)
        self.base = self.repo.commit("base")
        cwd = os.getcwd()
        os.chdir(self.repo.path)
        self.addCleanup(os.chdir, cwd)

    def run_main(self, argv):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            return dco.main(argv), out.getvalue()

    def test_all_signed(self):
        head = self.repo.commit("one\n\nSigned-off-by: Test <test@example.org>")
        self.assertEqual(self.run_main([self.base, head])[0], 0)

    def test_one_unsigned(self):
        self.repo.commit("one\n\nSigned-off-by: Test <test@example.org>")
        head = self.repo.commit("two")
        rc, out = self.run_main([self.base, head])
        self.assertEqual(rc, 1)
        self.assertIn(head, out)

    def test_bad_usage(self):
        self.assertEqual(self.run_main(["--all", "x"])[0], 2)
        self.assertEqual(self.run_main([self.base])[0], 2)
