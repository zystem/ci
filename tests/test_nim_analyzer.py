import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import nim_analyzer as na

# a fake docker: it reads --sarif:/out/X and --junit:/out/X from the arguments and writes them into the folder
# that is mounted at /out; FAKE_EXIT is its exit code, FAKE_BAD says what to write wrong
FAKE_DOCKER = """#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
out = [x.split(":", 1)[0] for x in a if x.startswith("-v") or ":/out" in x and not x.startswith("--")]
mount = [x for x in a if x.endswith(":/out")][0].split(":")[0]
sarif = [x for x in a if x.startswith("--sarif:")][0].split("/out/")[1]
junit = [x for x in a if x.startswith("--junit:")][0].split("/out/")[1]
bad = os.environ.get("FAKE_BAD", "")
if bad != "nosarif":
    open(os.path.join(mount, sarif), "w").write('{"version": "%s", "runs": []}' % ("2.0.0" if bad == "badsarif" else "2.1.0"))
if bad != "noxml":
    open(os.path.join(mount, junit), "w").write("<testsuite tests='%d'></testsuite>" % (0 if bad == "emptyxml" else 3))
open(os.path.join(mount, "args.txt"), "a").write(" ".join(a) + "\\n")
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""


def quiet(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*args)


class Tree(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.src = self.root / "src"
        (self.src / "src").mkdir(parents=True)
        (self.src / "src/lib.nim").write_text("echo 1\n")
        (self.src / "src/app.nim").write_text("echo 2\n")
        (self.src / "tools").mkdir()
        (self.src / "tools/deps.py").write_text(
            "import os, pathlib\npathlib.Path(os.environ['NIM_ANALYZER_DEPS'], 'pkg-1.0').mkdir()\n")
        bindir = self.root / "bin"
        bindir.mkdir()
        (bindir / "docker").write_text(FAKE_DOCKER)
        (bindir / "docker").chmod(0o755)
        old = os.environ.get("PATH", "")
        os.environ["PATH"] = str(bindir) + os.pathsep + old
        self.addCleanup(os.environ.__setitem__, "PATH", old)
        self.out = self.root / "out"
        for k in ("FAKE_EXIT", "FAKE_BAD"):
            self.addCleanup(os.environ.pop, k, None)

    def run_(self, project="src/lib.nim", **kw):
        argv = ["run", "--src=" + str(self.src), "--project=" + project, "--out=" + str(self.out)]
        for k, v in kw.items():
            argv.append("--%s=%s" % (k, v))
        return quiet(na.main, argv)


class Run(Tree):
    def test_clean_run(self):
        self.assertEqual(self.run_(), 0)
        self.assertTrue((self.out / "nim-analyzer.sarif").is_file())
        line = (self.out / "args.txt").read_text()
        for part in ("--read-only", "--tmpfs /tmp", "-e HOME=/tmp", ":/w:ro", ":/out",
                     na.IMAGE, "--root:/w", "src/lib.nim"):
            self.assertIn(part, line)
        self.assertNotIn("--fail-level", line)

    def test_exit_codes_are_the_verdict(self):
        for code in (1, 2, 3):
            os.environ["FAKE_EXIT"] = str(code)
            self.assertEqual(self.run_(), code)

    def test_a_missing_or_wrong_result_file_fails_with_exit_zero(self):
        for bad in ("nosarif", "noxml", "badsarif", "emptyxml"):
            os.environ["FAKE_BAD"] = bad
            shutil.rmtree(self.out, ignore_errors=True)   # a file of an earlier run must not count
            self.assertEqual(self.run_(), 1, bad)

    def test_several_projects_get_their_own_files(self):
        self.assertEqual(self.run_("src/lib.nim src/app.nim"), 0)
        self.assertEqual(sorted(p.name for p in self.out.glob("*.sarif")), ["nim-analyzer-0.sarif", "nim-analyzer-1.sarif"])

    def test_more_project_files_than_upload_steps_are_refused(self):
        self.assertEqual(self.run_(" ".join("src/p%d.nim" % i for i in range(na.MAX_PROJECTS + 1))), 1)

    def test_the_worst_exit_code_wins(self):
        os.environ["FAKE_EXIT"] = "1"
        self.assertEqual(self.run_("src/lib.nim src/app.nim"), 1)

    def test_deps_and_options(self):
        deps = self.root / "deps"
        (deps / "pkg-1.0").mkdir(parents=True)
        (deps / "stray-file").write_text("x")
        self.assertEqual(self.run_(deps=str(deps), args="-d:ssl --path:src"), 0)
        line = (self.out / "args.txt").read_text()
        self.assertIn("%s:/deps:ro" % deps.resolve(), line)
        self.assertIn("--path:/deps/pkg-1.0", line)
        self.assertNotIn("stray-file", line)
        self.assertIn("-d:ssl", line)
        self.assertIn("--path:/w/src", line)

    def test_bad_inputs(self):
        bad_projects = ["", "src/nope.nim", "../x.nim", "/etc/x.nim", "-x.nim", "src/lib.nims", "src/lib.nim;ls"]
        for p in bad_projects:
            self.assertEqual(self.run_(p), 1, p)
        for opt in ("--fail-level:error", "--root:/", "--nim-prefix:/x", "--include-dir:/", "-d:x;y",
                    "--path:../x", "--path:/etc", "--sarif:/x"):
            self.assertEqual(self.run_(args=opt), 1, opt)


class Deps(Tree):
    def test_script_fills_the_folder(self):
        d = self.root / "d"
        self.assertEqual(quiet(na.main, ["deps", "--src", str(self.src), "--script", "tools/deps.py", "--dir", str(d)]), 0)
        self.assertTrue((d / "pkg-1.0").is_dir())

    def test_only_a_py_file_of_the_repository(self):
        for script in ("../x.py", "/etc/x.py", "tools/none.py", "src/lib.nim", "-x.py", ""):
            self.assertEqual(quiet(na.main, ["deps", "--src=" + str(self.src), "--script=" + script,
                                             "--dir=" + str(self.root / "d")]), 1, script)

    def test_a_script_that_puts_nothing_fails(self):
        (self.src / "tools/none.py").write_text("pass\n")
        self.assertEqual(quiet(na.main, ["deps", "--src", str(self.src), "--script", "tools/none.py",
                                         "--dir", str(self.root / "d")]), 1)


# a fake docker for `nimble install --depsOnly`: it puts a package into the folder mounted at /nimble
# (as pkgs2/<name>-<version>/) and records its arguments; FAKE_NIMBLE_EXIT is its exit code
FAKE_NIMBLE = """#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
mount = [x for x in a if x.endswith(":/nimble")][0].split(":")[0]
work = [x for x in a if x.endswith(":/w:ro")][0].split(":")[0]
open(os.environ["FAKE_NIMBLE_LOG"], "w").write(" ".join(a))
if os.environ.get("FAKE_NIMBLE_EXIT", "0") == "0" and not os.environ.get("FAKE_NIMBLE_NONE"):
    os.makedirs(os.path.join(mount, "pkgs2", "pkg-1.0-abc"))
    open(os.path.join(mount, "pkgs2", "pkg-1.0-abc", "pkg.nim"), "w").write("echo 1\\n")
sys.exit(int(os.environ.get("FAKE_NIMBLE_EXIT", "0")))
"""
DIGEST = "sha256:" + "a" * 64
IMAGE = "ghcr.io/zystem/nim-upstream:2.4.2@" + DIGEST


class NimbleDeps(Tree):
    def setUp(self):
        super().setUp()
        docker = self.root / "bin" / "docker"
        docker.write_text(FAKE_NIMBLE)
        (self.src / "app.nimble").write_text('requires "nim"\n')
        self.d = self.root / "d"
        self.log = self.root / "nimble.log"
        os.environ["FAKE_NIMBLE_LOG"] = str(self.log)
        for k in ("FAKE_NIMBLE_EXIT", "FAKE_NIMBLE_NONE", "FAKE_NIMBLE_LOG"):
            self.addCleanup(os.environ.pop, k, None)

    def recorded(self):
        """The image word of the docker command that the fake saw (the one before `nimble install`)."""
        words = self.log.read_text().split()
        return words[words.index("nimble") - 1]

    def deps(self, *extra):
        return quiet(na.main, ["deps", "--src=" + str(self.src), "--nimble=true", "--dir=" + str(self.d), *extra])

    def test_packages_come_from_nimble_in_the_pinned_image(self):
        self.assertRegex(na.NIM_IMAGE, r"^ghcr\.io/zystem/nim:[0-9.]+-alpine@sha256:[0-9a-f]{64}$")
        self.assertEqual(self.deps(), 0)
        self.assertTrue((self.d / "pkg-1.0-abc" / "pkg.nim").is_file())
        self.assertEqual(self.recorded(), na.NIM_IMAGE)

    def test_the_command_is_the_one_of_ci(self):
        got = na.nimble_cmd(IMAGE, self.src, self.root, 1000, 1001)
        self.assertEqual(got[:2], ["docker", "run"])
        for part in ("--rm", "1000:1001", "NIMBLE_DIR=/nimble", "HOME=/tmp"):
            self.assertIn(part, got)
        self.assertEqual(got[-4:], ["nimble", "install", "--depsOnly", "-y"])
        self.assertIn(IMAGE, got)
        self.assertTrue(any(x.endswith(":/w:ro") for x in got))

    def test_a_given_image_wins(self):
        other = "ghcr.io/zystem/nim-upstream:2.4.4@sha256:" + "b" * 64
        self.assertEqual(self.deps("--image=" + other), 0)
        self.assertEqual(self.recorded(), other)

    def test_a_dockerfile_is_not_read(self):
        (self.src / "Dockerfile").write_text("FROM nim:2.4.2\n")
        self.assertEqual(self.deps(), 0)
        self.assertEqual(self.recorded(), na.NIM_IMAGE)

    def test_an_image_that_is_not_pinned_by_digest_fails(self):
        for image in ("ghcr.io/zystem/nim-upstream:2.4.2", "nim:latest", "$BASE", "x@sha256:abc", "-v/:/x@" + DIGEST):
            self.assertEqual(self.deps("--image=" + image), 1, image)

    def test_exactly_one_nimble_file(self):
        (self.src / "other.nimble").write_text("")
        self.assertEqual(self.deps(), 1)
        (self.src / "other.nimble").unlink()
        (self.src / "app.nimble").unlink()
        self.assertEqual(self.deps(), 1)

    def test_a_failed_nimble_or_no_package_fails(self):
        os.environ["FAKE_NIMBLE_EXIT"] = "3"
        self.assertEqual(self.deps(), 1)
        os.environ.pop("FAKE_NIMBLE_EXIT")
        os.environ["FAKE_NIMBLE_NONE"] = "1"
        self.assertEqual(self.deps(), 1)

    def test_a_script_and_nimble_together_are_refused(self):
        self.assertEqual(self.deps("--script=tools/deps.py"), 1)


class Pieces(unittest.TestCase):
    def test_image_is_pinned_by_digest(self):
        self.assertRegex(na.IMAGE, r"^ghcr\.io/zystem/nim-analyzer:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
