import argparse
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import release
from helpers import Repo, git

SHA1 = "0123456789abcdef0123456789abcdef01234567"
DIGEST = "sha256:" + "a" * 64


def quiet(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*args)


class Changelog(unittest.TestCase):
    TEXT = "# Changelog\n\n## 1.2.0 (2026-12-20)\n\n- new\n\n## [1.1.0]\n\n- old\n\n## v1.0.0\n\n- first\n## 1.0.0-rc1\n\n- rc\n"

    def test_sections(self):
        self.assertEqual(release.changelog_section(self.TEXT, "v1.2.0"), "- new\n")
        self.assertEqual(release.changelog_section(self.TEXT, "v1.1.0"), "- old\n")
        self.assertEqual(release.changelog_section(self.TEXT, "v1.0.0"), "- first\n")
        self.assertEqual(release.changelog_section(self.TEXT, "v1.0.0-rc1"), "- rc\n")

    def test_missing_or_empty(self):
        with self.assertRaises(release.Fail):
            release.changelog_section(self.TEXT, "v9.9.9")
        with self.assertRaises(release.Fail):
            release.changelog_section("## 2.0.0\n\n## 1.0.0\n- x\n", "v2.0.0")


class Pieces(unittest.TestCase):
    def test_tag_pattern(self):
        for good in ("v1.2.3", "v0.0.1-rc.1", "v10.20.30", "v0.3.1.4", "v0.3.1.4-rc.1"):
            self.assertTrue(release.TAG.match(good), good)
        for bad in ("1.2.3", "v1.2", "-v1.2.3", "v1.2.3;x", "v1.2.3-", "v1.2.3.4.5", "v1.2.3."):
            self.assertFalse(release.TAG.match(bad), bad)

    def test_changed_files(self):
        self.assertEqual(release.changed_files(" M a.txt\0?? dir/b c\0"), ["a.txt", "dir/b c"])
        self.assertEqual(release.changed_files(""), [])

    def test_identity_regexp(self):
        r = release.identity_regexp("zystem/ci/.github/workflows/release-program.yml")
        self.assertEqual(r, r"^https://github\.com/zystem/ci/\.github/workflows/release\-program\.yml@")

    def test_go_build_args(self):
        args = release.go_build_args("t", "./cmd/t", "v1.0.0", SHA1, "main.version", "main.commit", "/o/t")
        self.assertEqual(args, ["go", "build", "-trimpath", "-buildvcs=false",
                                "-ldflags=-s -w -X main.version=v1.0.0 -X main.commit=" + SHA1,
                                "-o", "/o/t", "./cmd/t"])
        self.assertEqual(release.binary_name("t", "windows/amd64"), "t-windows-amd64.exe")
        self.assertEqual(release.binary_name("t", "linux/arm64"), "t-linux-arm64")

    def test_go_build_refuses_bad_values(self):
        base = dict(name="t", main="./cmd/t", version="v1.0.0", commit=SHA1, platforms="linux/amd64",
                    version_var="main.version", commit_var="main.commit", out="/nonexistent")
        for key, bad in (("main", "-toolexec=x"), ("main", "../x"), ("version", "v1"), ("commit", "abc"),
                         ("platforms", "linux"), ("version_var", "main.v -X x=y"), ("name", "-o")):
            a = argparse.Namespace(**dict(base, **{key: bad}))
            with self.assertRaises(release.Fail, msg=key):
                release.cmd_go_build(a)

    def test_parse_images(self):
        self.assertEqual(release.parse_images("ghcr.io/zystem/x@%s\n\n" % DIGEST),
                         [{"name": "ghcr.io/zystem/x", "digest": DIGEST}])
        self.assertEqual(release.parse_images(""), [])
        for bad in ("ghcr.io/x:1.0", "ghcr.io/x@sha256:abc", "-x@" + DIGEST):
            with self.assertRaises(release.Fail):
                release.parse_images(bad)
        with self.assertRaises(release.Fail):
            release.parse_images("a@%s\na@%s" % (DIGEST, DIGEST))

    def test_spdx_predicate(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            p.write_text(json.dumps({"spdxVersion": "SPDX-2.3"}))
            self.assertEqual(release.spdx_predicate(p), "https://spdx.dev/Document/v2.3")
            p.write_text("{}")
            with self.assertRaises(release.Fail):
                release.spdx_predicate(p)


class GoDocuments(unittest.TestCase):
    def test_args(self):
        self.assertEqual(release.cyclonedx_args("v1.12.0", "/o/t.cdx.json"),
                         ["go", "run", "github.com/CycloneDX/cyclonedx-gomod/cmd/cyclonedx-gomod@v1.12.0",
                          "mod", "-json", "-licenses", "-output", "/o/t.cdx.json"])
        self.assertEqual(release.openvex_args("v1.10.0"),
                         ["go", "run", "golang.org/x/vuln/cmd/govulncheck@v1.10.0", "-format", "openvex", "./..."])

    def test_documents_checked(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            p.write_text(json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.6"}))
            release.check_cyclonedx(p)
            for bad in ({"bomFormat": "SPDX", "specVersion": "1.6"}, {"bomFormat": "CycloneDX"}, []):
                p.write_text(json.dumps(bad))
                with self.assertRaises(release.Fail):
                    release.check_cyclonedx(p)
            p.write_text(json.dumps({"@context": "https://openvex.dev/ns/v0.2.0", "statements": []}))
            release.check_openvex(p)
            p.write_text(json.dumps({"@context": "https://openvex.dev/ns/v0.2.0"}))  # nothing found
            release.check_openvex(p)
            for bad in ({"@context": "https://example.org", "statements": []},
                        {"@context": "https://openvex.dev/ns/v0.2.0", "statements": {}}, []):
                p.write_text(json.dumps(bad))
                with self.assertRaises(release.Fail):
                    release.check_openvex(p)

    def test_refuses_bad_values(self):
        base = dict(name="t", out="/nonexistent", cyclonedx_version="", govulncheck_version="", list="/nonexistent")
        for k, v in (("name", "-t"), ("cyclonedx_version", "latest"), ("govulncheck_version", "v1.10.0 -x")):
            a = argparse.Namespace(**dict(base, **{k: v}))
            with self.assertRaises(release.Fail):
                quiet(release.cmd_go_documents, a)


class SbomPost(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = Path(self.tmp.name) / "src"
        (self.src / ".github").mkdir(parents=True)
        self.sbom = Path(self.tmp.name) / "s.spdx.json"
        self.sbom.write_text(json.dumps({"spdxVersion": "SPDX-2.3", "packages": []}))

    def tearDown(self):
        self.tmp.cleanup()

    def post(self, body, name=".github/post.py"):
        (self.src / name).write_text(body)
        return argparse.Namespace(src=str(self.src), script=name, sbom=str(self.sbom))

    def test_script_adds_a_package(self):
        a = self.post("import json, sys\n"
                      "d = json.load(open(sys.argv[1]))\n"
                      "d['packages'].append({'name': 'vendored'})\n"
                      "json.dump(d, open(sys.argv[1], 'w'))\n")
        self.assertEqual(quiet(release.cmd_sbom_post, a), 0)
        self.assertEqual(json.loads(self.sbom.read_text())["packages"], [{"name": "vendored"}])

    def test_script_that_breaks_the_sbom_fails(self):
        a = self.post("import sys\nopen(sys.argv[1], 'w').write('{}')\n")
        with self.assertRaises(release.Fail):
            quiet(release.cmd_sbom_post, a)

    def test_script_that_fails_fails(self):
        a = self.post("raise SystemExit(3)\n")
        with self.assertRaises(release.Fail):
            quiet(release.cmd_sbom_post, a)

    def test_only_a_py_file_of_the_repository(self):
        outside = Path(self.tmp.name) / "evil.py"
        outside.write_text("")
        for bad in ("../evil.py", "-x.py", ".github/post.sh", ".github/missing.py", ""):
            with self.assertRaises(release.Fail):
                release.caller_script(self.src, bad)


class Files(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        for name in ("t-linux-amd64", "t-darwin-arm64", "t.tgz", "t-linux-amd64.intoto.jsonl", "SHA256SUMS"):
            (self.dir / name).write_text(name)
        (self.dir / "sub").mkdir()
        (self.dir / "sub" / "t.tgz").write_text("other")

    def test_resolve(self):
        files = release.resolve_files(self.dir, ["t-*", "t.tgz"])
        self.assertEqual([f.name for f in files], ["t-darwin-arm64", "t-linux-amd64", "t.tgz"])

    def test_pattern_without_match_fails(self):
        with self.assertRaises(release.Fail):
            release.resolve_files(self.dir, ["t-*", "missing-*"])

    def test_outside_and_duplicates_fail(self):
        for patterns in (["../*"], ["/etc/passwd"], ["t.tgz", "sub/t.tgz"]):
            with self.assertRaises(release.Fail, msg=patterns):
                release.resolve_files(self.dir, patterns)

    def test_files_bundles_sums(self):
        lst = self.dir / "list.txt"
        bundle = self.dir / "bundle.jsonl"
        bundle.write_text('{"mediaType":"x"}\n')
        out = self.dir / "out"
        os.environ.pop("GITHUB_OUTPUT", None)
        self.assertEqual(quiet(release.main, ["files", "--dir", str(self.dir), "--patterns", "t-*\n", "--list", str(lst)]), 0)
        self.assertEqual(quiet(release.main, ["bundles", "--bundle", str(bundle), "--list", str(lst)]), 0)
        self.assertEqual((self.dir / "t-darwin-arm64.intoto.jsonl").read_text(), '{"mediaType":"x"}\n')
        out.mkdir()
        self.assertEqual(quiet(release.main, ["sums", "--dir", str(out), "--list", str(lst), "--extra", str(bundle)]), 0)
        lines = (out / "SHA256SUMS").read_text().splitlines()
        self.assertEqual([ln.split("  ")[1] for ln in lines], ["bundle.jsonl", "t-darwin-arm64", "t-linux-amd64"])
        self.assertEqual(lines[1].split("  ")[0], release.sha256(self.dir / "t-darwin-arm64"))

    def test_sums_name(self):
        lst = self.dir / "list.txt"
        out = self.dir / "out"
        out.mkdir()
        os.environ.pop("GITHUB_OUTPUT", None)
        (self.dir / "SHA256SUMS-1.2.3").write_text("sums")
        (self.dir / "SHA256SUMS-1.2.3.sigstore.json").write_text("sig")
        self.assertEqual(quiet(release.main, ["files", "--dir", str(self.dir), "--patterns", "SHA256SUMS*\nt-linux-amd64\n",
                                              "--list", str(lst), "--sums-name", "SHA256SUMS-1.2.3"]), 0)
        self.assertEqual([Path(x).name for x in lst.read_text().split()], ["SHA256SUMS", "t-linux-amd64"])
        self.assertEqual(quiet(release.main, ["sums", "--dir", str(out), "--list", str(lst), "--sums-name", "SHA256SUMS-1.2.3"]), 0)
        self.assertTrue((out / "SHA256SUMS-1.2.3").is_file())
        self.assertFalse((out / "SHA256SUMS").exists())
        for bad in ("", "-x", "a/b", "../x", "a b"):
            with self.assertRaises(release.Fail, msg=bad):
                release.sums_names(bad)
        self.assertEqual(release.sums_names("SHA256SUMS"), ("SHA256SUMS", "SHA256SUMS.sigstore.json"))

    def test_github_output_multiline(self):
        out = self.dir / "gh_output"
        os.environ["GITHUB_OUTPUT"] = str(out)
        try:
            release.github_output("paths", "a\nb")
        finally:
            del os.environ["GITHUB_OUTPUT"]
        lines = out.read_text().splitlines()
        self.assertTrue(lines[0].startswith("paths<<EOF_"))
        self.assertEqual(lines[1:3], ["a", "b"])
        self.assertEqual(lines[3], lines[0].split("<<")[1])


class Include(unittest.TestCase):
    def test_include(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "src", Path(d) / "out"
            src.mkdir()
            (src / "LICENSE").write_text("MIT")
            lst = Path(d) / "included.txt"
            inc = ["include", "--src", str(src), "--out", str(out), "--list", str(lst), "--paths"]
            self.assertEqual(quiet(release.main, inc + [""]), 0)
            self.assertEqual(release.read_optional_list(lst), [])
            self.assertEqual(quiet(release.main, inc + ["LICENSE"]), 0)
            self.assertEqual((out / "LICENSE").read_text(), "MIT")
            self.assertEqual(release.read_optional_list(lst), [(out / "LICENSE").resolve()])
            self.assertEqual(quiet(release.main, inc + ["../src/LICENSE"]), 1)
            self.assertEqual(quiet(release.main, inc + ["NOPE"]), 1)


def ssh_key(directory, name):
    key = Path(directory) / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)], check=True)
    return key


class Check(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)
        self._keys = tempfile.TemporaryDirectory()
        self.addCleanup(self._keys.cleanup)
        self.keys = Path(self._keys.name)
        self.repo.commit("first")
        self.repo.publish_main()
        cwd = os.getcwd()
        os.chdir(self.repo.path)
        self.addCleanup(os.chdir, cwd)

    def check(self, tag, signers=None, ref_type="tag"):
        argv = ["check", "--tag", tag, "--ref-type", ref_type, "--branch", "main"]
        if signers:
            argv += ["--allowed-signers", str(signers)]
        return quiet(release.main, argv)

    def signed_tag(self, tag, key):
        git(self.repo.path, "-c", "gpg.format=ssh", "-c", "user.signingkey=" + str(key),
            "tag", "-s", "-m", "release " + tag, tag)

    def signers_file(self, key):
        f = self.keys / "allowed_signers"
        f.write_text("test@example.org " + Path(str(key) + ".pub").read_text())
        return f

    def test_lightweight_tag_without_signers_passes(self):
        git(self.repo.path, "tag", "v1.0.0")
        self.assertEqual(self.check("v1.0.0"), 0)

    def test_branch_push_fails(self):
        git(self.repo.path, "tag", "v1.0.0")
        self.assertEqual(self.check("v1.0.0", ref_type="branch"), 1)

    def test_dirty_tree_fails(self):
        git(self.repo.path, "tag", "v1.0.0")
        (self.repo.path / "new.txt").write_text("x")
        self.assertEqual(self.check("v1.0.0"), 1)

    def test_tag_not_on_main_fails(self):
        self.repo.commit("second")
        git(self.repo.path, "tag", "v1.0.0")
        self.assertEqual(self.check("v1.0.0"), 1)

    def test_signed_tag(self):
        key = ssh_key(self.keys, "good")
        self.signed_tag("v1.0.0", key)
        self.assertEqual(self.check("v1.0.0", self.signers_file(key)), 0)

    def test_signed_by_another_key_fails(self):
        good, bad = ssh_key(self.keys, "good"), ssh_key(self.keys, "bad")
        self.signed_tag("v1.0.0", bad)
        self.assertEqual(self.check("v1.0.0", self.signers_file(good)), 1)

    def test_unsigned_annotated_and_lightweight_fail(self):
        key = ssh_key(self.keys, "good")
        signers = self.signers_file(key)
        git(self.repo.path, "tag", "-a", "-m", "x", "v1.0.0")
        self.assertEqual(self.check("v1.0.0", signers), 1)
        git(self.repo.path, "tag", "v1.0.1")
        self.assertEqual(self.check("v1.0.1", signers), 1)

    def test_tag_message(self):
        key = ssh_key(self.keys, "good")
        self.signed_tag("v1.0.0", key)
        self.assertEqual(release.tag_message("v1.0.0"), "release v1.0.0\n")
