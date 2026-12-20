import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import junit_check

GOOD = '<testsuites><testsuite tests="3" failures="0" errors="0"/></testsuites>'
BAD = '<testsuite tests="2" failures="1" errors="0"/>'


class Check(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8")

    def check(self, *required):
        with contextlib.redirect_stdout(io.StringIO()):
            return junit_check.check(self.dir, list(required))

    def test_good(self):
        self.write("a.xml", GOOD)
        self.assertEqual(self.check("a"), ([], 3, 0))

    def test_failure_counts(self):
        self.write("a.xml", GOOD)
        self.write("b.xml", BAD)
        problems, total, failed = self.check()
        self.assertEqual((total, failed), (5, 1))
        self.assertEqual(problems, ["1 test(s) failed"])

    def test_missing_unclosed_empty(self):
        self.write("cut.xml", "<testsuites><testsuite tests='1'>")
        self.write("empty.xml", '<testsuite tests="0"/>')
        problems, _, _ = self.check("absent")
        self.assertEqual(len(problems), 3)
        self.assertTrue(problems[0].startswith("missing result file: absent.xml"))

    def test_no_files(self):
        problems, _, _ = self.check()
        self.assertEqual(len(problems), 1)

    def test_failed_case_without_counts_in_attributes(self):
        self.write("a.xml", '<testsuite><testcase name="x"><failure/></testcase>'
                            '<testcase name="y"><skipped/></testcase><testcase name="z"/></testsuite>')
        problems, total, failed = self.check()
        self.assertEqual((total, failed), (3, 2))


def fuzz_case(name, requested, measured, inner=""):
    props = ""
    if requested is not None:
        props = ('<properties><property name="seconds_requested" value="%s"/>'
                 '<property name="seconds_measured" value="%s"/>'
                 '<property name="execs" value="10"/></properties>' % (requested, measured))
    return '<testcase name="%s">%s%s</testcase>' % (name, props, inner)


class Fuzz(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def check(self, *cases):
        (self.dir / "fuzz.xml").write_text("<testsuite>%s</testsuite>" % "".join(cases), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            return junit_check.check(self.dir, ["fuzz"], fuzz=True)[0]

    def test_full_time(self):
        self.assertEqual(self.check(fuzz_case("A", 30, 29.5), fuzz_case("B", 30, 27)), [])

    def test_short_run(self):
        problems = self.check(fuzz_case("A", 30, 26.9))
        self.assertEqual(len(problems), 1)
        self.assertIn("less than 90", problems[0])

    def test_missing_properties(self):
        problems = self.check(fuzz_case("A", None, None))
        self.assertEqual(len(problems), 1)
        self.assertIn("no numeric", problems[0])

    def test_crash_is_failure(self):
        problems = self.check(fuzz_case("A", 30, 30, "<failure message='crash'/>"))
        self.assertEqual(problems, ["1 test(s) failed"])

    def test_cut_file(self):
        (self.dir / "fuzz.xml").write_text("<testsuite>" + fuzz_case("A", 30, 30), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            problems = junit_check.check(self.dir, ["fuzz"], fuzz=True)[0]
        self.assertEqual(len(problems), 1)
        self.assertIn("not well-formed", problems[0])
