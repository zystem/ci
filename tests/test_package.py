import contextlib
import hashlib
import io
import os
import stat
import tarfile
import tempfile
import unittest
from pathlib import Path

import package

FAKE_NFPM = """#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
cfg = a[a.index("--config") + 1]
kind = a[a.index("--packager") + 1]
target = a[a.index("--target") + 1]
text = open(cfg).read()
name = [l.split(":", 1)[1].strip() for l in text.splitlines() if l.startswith("name:")][0]
ver = os.environ["VERSION"]
extra = os.urandom(4).hex() if os.environ.get("FAKE_RANDOM") else ""
text = text.replace(os.environ["BUILD_DIR"], "<BUILD>")
body = "kind=%s\\nepoch=%s\\ncwd=%s\\n%s\\n%s" % (kind, os.environ["SOURCE_DATE_EPOCH"], os.getcwd(), text, extra)
open(os.path.join(target, "%s_%s_%s.%s" % (name, ver, os.environ["ARCH"], kind)), "w").write(body)
"""

FAKE_APPIMAGETOOL = """#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
rt = a[a.index("--runtime-file") + 1]
appdir, target = a[-2], a[-1]
files = []
for d, _, fs in os.walk(appdir):
    for f in fs:
        p = os.path.join(d, f)
        files.append((os.path.relpath(p, appdir), os.path.islink(p), int(os.lstat(p).st_mtime)))
body = "ARCH=%s\\nepoch=%s\\nruntime=%s\\n%s\\n" % (os.environ["ARCH"], os.environ["SOURCE_DATE_EPOCH"], os.path.basename(rt), sorted(files))
open(target, "w").write(body)
"""

CONFIG = "name: prog\narch: ${ARCH}\nversion: ${VERSION}\ncontents:\n  - src: ${BUILD_DIR}/prog\n    dst: /usr/bin/prog\n"


def quiet(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*args)


class Tree(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.src = self.root / "src"
        (self.src / "packaging/appimage").mkdir(parents=True)
        (self.src / "packaging/nfpm.yaml").write_text(CONFIG)
        (self.src / "packaging/appimage/prog.desktop").write_text("[Desktop Entry]\n")
        (self.src / "packaging/appimage/prog.png").write_bytes(b"png")
        self.tools = self.root / "tools"
        self.tools.mkdir()
        for name, body in (("nfpm", FAKE_NFPM), ("appimagetool", FAKE_APPIMAGETOOL)):
            (self.tools / name).write_text(body)
            (self.tools / name).chmod(0o755)
        (self.tools / "runtime-x86_64").write_bytes(b"rt")
        (self.tools / "runtime-aarch64").write_bytes(b"rt")
        self.binary = self.root / "prog-linux-amd64"
        self.binary.write_bytes(b"\x7fELF binary")
        self.out = self.root / "out"

    def args(self, **kw):
        base = ["--name", "prog", "--binary", str(self.binary), "--version", "v1.2.3", "--arch", "amd64",
                "--kinds", "deb rpm appimage", "--src", str(self.src), "--tools", str(self.tools),
                "--out", str(self.out), "--date", "1700000000"]
        for k, v in kw.items():
            base += ["--" + k.replace("_", "-"), v]
        return base

    def build(self, **kw):
        return quiet(package.main, ["build"] + self.args(**kw))


class Build(Tree):
    def test_three_packages(self):
        self.assertEqual(self.build(), 0)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ["prog-1.2.3-x86_64.AppImage", "prog_1.2.3_amd64.deb", "prog_1.2.3_amd64.rpm"])

    def test_placeholders_filled_and_date_and_cwd(self):
        self.build()
        text = (self.out / "prog_1.2.3_amd64.deb").read_text()
        self.assertIn("epoch=1700000000", text)
        self.assertIn("cwd=" + str(self.src.resolve()), text)
        self.assertIn("version: 1.2.3", text)       # no v
        self.assertIn("arch: amd64", text)
        self.assertNotIn("${", text)
        # the binary is the one given, under the name of the program
        self.assertIn("src: <BUILD>/prog\n", text)

    def test_appimage_arm64_uses_the_aarch64_runtime(self):
        self.binary.write_bytes(b"arm")
        self.build(arch="arm64", kinds="appimage")
        text = (self.out / "prog-1.2.3-aarch64.AppImage").read_text()
        self.assertIn("ARCH=aarch64", text)
        self.assertIn("runtime=runtime-aarch64", text)

    def test_appimage_has_binary_apprun_link_and_the_commit_time(self):
        self.build(kinds="appimage")
        text = (self.out / "prog-1.2.3-x86_64.AppImage").read_text()
        self.assertIn("('AppRun', True, 1700000000)", text)  # a link to the binary, with the time of the commit
        self.assertIn("('usr/bin/prog', False, 1700000000)", text)
        self.assertIn("('prog.desktop', False, 1700000000)", text)

    def test_own_apprun_is_kept(self):
        (self.src / "packaging/appimage/AppRun").write_text("#!/bin/sh\n")
        self.build(kinds="appimage")
        self.assertIn("('AppRun', False, ", (self.out / "prog-1.2.3-x86_64.AppImage").read_text())

    def test_list_file(self):
        lst = self.root / "list.txt"
        self.build(kinds="deb rpm", list=str(lst))
        self.assertEqual(sorted(Path(l).name for l in lst.read_text().splitlines()),
                         ["prog_1.2.3_amd64.deb", "prog_1.2.3_amd64.rpm"])

    def test_a_run_that_differs_is_refused(self):
        os.environ["FAKE_RANDOM"] = "1"
        self.addCleanup(os.environ.pop, "FAKE_RANDOM", None)
        self.assertEqual(self.build(kinds="deb"), 1)

    def test_nfpm_failure_is_refused(self):
        (self.tools / "nfpm").write_text("#!/bin/sh\nexit 3\n")
        self.assertEqual(self.build(kinds="deb"), 1)

    def test_bad_inputs(self):
        for kw in ({"name": "Bad Name"}, {"version": "v1.2"}, {"version": "1.2.3;x"}, {"kinds": "zip"},
                   {"kinds": ""}, {"binary": str(self.root / "nope")}, {"nfpm_config": "packaging/none.yaml"}):
            self.assertEqual(self.build(**kw), 1, kw)

    def test_appimage_needs_desktop_and_icon(self):
        (self.src / "packaging/appimage/prog.png").unlink()
        self.assertEqual(self.build(kinds="appimage"), 1)
        (self.src / "packaging/appimage/prog.png").write_bytes(b"x")
        (self.src / "packaging/appimage/prog.desktop").unlink()
        self.assertEqual(self.build(kinds="appimage"), 1)

    def test_date_from_git(self):
        from helpers import Repo
        repo = Repo()
        self.addCleanup(repo.close)
        repo.commit("one")
        epoch = package.commit_date(repo.path)
        self.assertGreater(epoch, 1_600_000_000)
        with self.assertRaises(package.Fail):
            package.commit_date(self.root / "no-repo")


class Release(Tree):
    def test_every_linux_binary(self):
        dist = self.root / "dist"
        dist.mkdir()
        for arch in ("amd64", "arm64"):
            (dist / ("prog-linux-" + arch)).write_bytes(b"bin-" + arch.encode())
        (dist / "prog-darwin-arm64").write_bytes(b"mac")
        argv = ["release", "--name", "prog", "--version", "v1.2.3", "--platforms", "linux/amd64 linux/arm64 darwin/arm64",
                "--kinds", "deb appimage", "--src", str(self.src), "--tools", str(self.tools), "--dist", str(dist)]
        os.environ["SOURCE_DATE_EPOCH_UNUSED"] = "1"
        # the date is the one of HEAD of --src: make src a repository
        from helpers import Repo, git
        git(self.src, "init", "-q", "-b", "main")
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "x")
        self.assertEqual(quiet(package.main, argv), 0)
        self.assertEqual(sorted(p.name for p in dist.iterdir() if "." in p.name and p.name != "prog-darwin-arm64"),
                         ["prog-1.2.3-aarch64.AppImage", "prog-1.2.3-x86_64.AppImage",
                          "prog_1.2.3_amd64.deb", "prog_1.2.3_arm64.deb"])

    def test_no_linux_platform_is_refused(self):
        with self.assertRaises(package.Fail):
            package.linux_arches("darwin/arm64 windows/amd64")
        self.assertEqual(package.linux_arches("linux/amd64 linux/riscv64 linux/amd64"), ["amd64"])


class Pieces(unittest.TestCase):
    def test_fill(self):
        self.assertEqual(package.fill("${BUILD_DIR}/x ${VERSION} ${ARCH} ${OTHER}", "/b", "1.0.0", "arm64"),
                         "/b/x 1.0.0 arm64 ${OTHER}")

    def test_kinds(self):
        self.assertEqual(package.kinds_of("deb  rpm"), ["deb", "rpm"])
        with self.assertRaises(package.Fail):
            package.kinds_of("deb exe")

    def test_pins_are_sha256_https(self):
        for name, (url, want) in package.PINS.items():
            self.assertTrue(url.startswith("https://"), name)
            self.assertRegex(want, r"^[0-9a-f]{64}$", name)


class Fetch(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    @staticmethod
    def opener(data):
        def open_(url, timeout=0):
            return io.BytesIO(data)
        return open_

    def test_good_hash_is_kept(self):
        data = b"tool"
        package.fetch("https://x/y", hashlib.sha256(data).hexdigest(), self.dir / "t", self.opener(data))
        self.assertEqual((self.dir / "t").read_bytes(), data)
        self.assertFalse((self.dir / "t.part").exists())

    def test_wrong_hash_is_removed(self):
        with self.assertRaises(package.Fail):
            package.fetch("https://x/y", "0" * 64, self.dir / "t", self.opener(b"other"))
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_http_is_refused(self):
        with self.assertRaises(package.Fail):
            package.fetch("http://x/y", "0" * 64, self.dir / "t", self.opener(b""))

    def test_too_large_is_refused(self):
        old = package.MAX_DOWNLOAD
        package.MAX_DOWNLOAD = 4
        self.addCleanup(setattr, package, "MAX_DOWNLOAD", old)
        with self.assertRaises(package.Fail):
            package.fetch("https://x/y", "0" * 64, self.dir / "t", self.opener(b"12345678"))
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_tools_extracts_nfpm_and_checks_the_pins(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            body = b"#!/bin/sh\n"
            info = tarfile.TarInfo("nfpm")
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
            other = tarfile.TarInfo("README")
            other.size = 0
            t.addfile(other, io.BytesIO(b""))
        data = buf.getvalue()
        url, _ = package.PINS["nfpm"]
        old = package.PINS["nfpm"]
        package.PINS["nfpm"] = (url, hashlib.sha256(data).hexdigest())
        self.addCleanup(package.PINS.__setitem__, "nfpm", old)
        real_open = package.urllib.request.urlopen
        package.urllib.request.urlopen = self.opener(data)
        self.addCleanup(setattr, package.urllib.request, "urlopen", real_open)
        # the default argument of fetch is bound at definition: call it through a wrapper
        orig = package.fetch
        package.fetch = lambda u, w, d: orig(u, w, d, self.opener(data))
        self.addCleanup(setattr, package, "fetch", orig)
        self.assertEqual(quiet(package.main, ["tools", "--dir", str(self.dir / "t"), "--kinds", "deb"]), 0)
        nf = self.dir / "t" / "nfpm"
        self.assertTrue(nf.is_file())
        self.assertTrue(nf.stat().st_mode & stat.S_IXUSR)
        self.assertFalse((self.dir / "t" / "nfpm.tar.gz").exists())


if __name__ == "__main__":
    unittest.main()
