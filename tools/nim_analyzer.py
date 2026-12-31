#!/usr/bin/env python3
"""Runs nim-analyzer (the owner's static analyser of Nim code) in its image and checks what it wrote.

Used by nim-analyzer.yml. docker is started with an argument list, never through a shell.

  deps   put the nimble packages of the project into a folder: either run a script
         of the caller's repository (--script; it gets the folder in the environment
         variable NIM_ANALYZER_DEPS), or run `nimble install --depsOnly` in the Nim
         image of the project (--nimble, see nimble_deps)
  run    analyse each project file; SARIF 2.1.0 and JUnit XML go to the output
         folder; the verdict is the analyser's exit code (0 nothing found, 1
         findings, 2 the analysis is incomplete, 3 internal error) and the result
         files: one that is missing or not readable is a failure even when the
         exit code is 0

No option turns a rule or a file off and --fail-level stays at its default: a
finding is mended in the code. The compiler options that may be given are -d:X,
--define:X and --path:DIR (relative to the repository).

The image holds the analyser and the Nim 2.4.2 toolchain it checks code with, so
the Nim of the runner does not matter; the project must compile with Nim 2.4.2,
or the analysis is incomplete (exit code 2).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True

# Pinned by digest. One place: a project gets a new analyser by taking a new zystem/ci.
IMAGE = ("ghcr.io/zystem/nim-analyzer:0.3.2@"
         "sha256:4d741d0d359cc2f6a6e27455baf24f7c392f97db8ab1ffd2ad39bfd7f0706b9e")

# One SARIF upload step per file in the workflow (a category each), so the number is fixed there too.
MAX_PROJECTS = 4
PROJECT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*\.nim$")
DEFINE = re.compile(r"^(-d|--define):[A-Za-z_][A-Za-z0-9_]*(=[A-Za-z0-9_.-]*)?$")
PATH_OPT = re.compile(r"^--path:[A-Za-z0-9_][A-Za-z0-9_./-]*$")
FROM_LINE = re.compile(r"^FROM\s+(.*)$", re.MULTILINE | re.IGNORECASE)
IMAGE_REF = re.compile(r"^[a-z0-9][a-z0-9./_-]*(:[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}$")


class Fail(Exception):
    pass


def run(cmd, **kw):
    print("+ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=False, **kw)


def inside(src, relative, what):
    """The path as a file or folder inside the checkout; refuses anything else."""
    root = Path(src).resolve()
    if not relative or relative.startswith("-") or Path(relative).is_absolute():
        raise Fail("%s must be a path inside the repository: %r" % (what, relative))
    p = (root / relative).resolve()
    if p != root and root not in p.parents:
        raise Fail("%s is outside the repository: %r" % (what, relative))
    return p


def projects(text, src):
    files = text.split()
    if not files:
        raise Fail("no project file")
    if len(files) > MAX_PROJECTS:
        raise Fail("%d project files, at most %d (one SARIF upload step each)" % (len(files), MAX_PROJECTS))
    for f in files:
        if not PROJECT.match(f) or ".." in Path(f).parts:
            raise Fail("project file is not valid: %r" % f)
        if not inside(src, f, "project file").is_file():
            raise Fail("project file %s does not exist" % f)
    return files


def compiler_options(text, src):
    """-d:X, --define:X and --path:DIR only; nothing that could switch a check off."""
    out = []
    for opt in text.split():
        if DEFINE.match(opt):
            out.append(opt)
        elif PATH_OPT.match(opt):
            out.append("--path:/w/" + str(inside(src, opt.split(":", 1)[1], "--path").relative_to(Path(src).resolve())))
        else:
            raise Fail("compiler option %r is not allowed (only -d:X, --define:X, --path:DIR)" % opt)
    return out


def docker_args(src, out, deps, files, options, uid, gid):
    """One `docker run` per project file: the checkout read-only at /w, the output folder at /out."""
    cmds = []
    paths = []
    if deps:
        paths = ["--path:/deps/" + d.name for d in sorted(Path(deps).iterdir()) if d.is_dir()]
    for i, f in enumerate(files):
        base = "nim-analyzer-%d" % i if len(files) > 1 else "nim-analyzer"
        cmd = ["docker", "run", "--rm", "--read-only", "--tmpfs", "/tmp", "-u", "%d:%d" % (uid, gid),
               "-e", "HOME=/tmp", "-v", "%s:/w:ro" % Path(src).resolve(), "-v", "%s:/out" % Path(out).resolve()]
        if deps:
            cmd += ["-v", "%s:/deps:ro" % Path(deps).resolve()]
        cmd += ["-w", "/w", IMAGE, "--root:/w", "--sarif:/out/%s.sarif" % base, "--junit:/out/%s.xml" % base,
                *options, *paths, f]
        cmds.append((f, base, cmd))
    return cmds


def check_results(out, base):
    """Problems with the two result files of one run (empty when both are good)."""
    problems = []
    xml_path, sarif_path = Path(out) / (base + ".xml"), Path(out) / (base + ".sarif")
    try:
        root = ET.parse(xml_path).getroot()
        suite = root.find("testsuite") if root.tag == "testsuites" else root
        if suite is None or int(suite.get("tests", "0")) == 0:
            problems.append("%s has no test cases" % xml_path.name)
    except (OSError, ET.ParseError, ValueError) as e:
        problems.append("%s cannot be read: %s" % (xml_path.name, e))
    try:
        sarif = json.loads(sarif_path.read_text(encoding="utf-8"))
        if sarif.get("version") != "2.1.0":
            problems.append("%s is version %r, not 2.1.0" % (sarif_path.name, sarif.get("version")))
    except (OSError, ValueError) as e:
        problems.append("%s cannot be read: %s" % (sarif_path.name, e))
    return problems


def builder_image(text):
    """The image of the first FROM line of a Dockerfile (the Nim image the program is built in).

    Options such as --platform=... are skipped. The image must be pinned by digest."""
    m = FROM_LINE.search(text)
    words = [w for w in m.group(1).split() if not w.startswith("--")] if m else []
    if not words:
        raise Fail("no FROM line in the Dockerfile")
    return pinned_image(words[0], "the first FROM line")


def pinned_image(image, what):
    if not IMAGE_REF.match(image):
        raise Fail("%s is not an image pinned by digest (name[:tag]@sha256:...): %r" % (what, image))
    return image


def nimble_file(src):
    """The one .nimble file in the root of the checkout."""
    files = sorted(Path(src).glob("*.nimble"))
    if len(files) != 1:
        raise Fail("expected exactly one .nimble file in the root of the repository, found %d" % len(files))
    return files[0]


def nimble_cmd(image, work, nimble_dir, uid, gid):
    """`nimble install --depsOnly` in the Nim image: not as root, a copy of the .nimble file only
    (read-only), the package folder (NIMBLE_DIR) writable; the same command as the one in CI."""
    return ["docker", "run", "--rm", "-u", "%d:%d" % (uid, gid), "-e", "HOME=/tmp", "-e", "NIMBLE_DIR=/nimble",
            "--tmpfs", "/tmp", "-v", "%s:/nimble" % Path(nimble_dir).resolve(),
            "-v", "%s:/w:ro" % Path(work).resolve(), "-w", "/w", image, "nimble", "install", "--depsOnly", "-y"]


def nimble_deps(src, image, out):
    """Installs the packages of the .nimble file into out, one folder each (the pkgs2 folders of nimble).
    The image is the first FROM line of the Dockerfile when none is given."""
    nimble = nimble_file(src)
    if image:
        image = pinned_image(image, "the Nim image")
    else:
        dockerfile = Path(src) / "Dockerfile"
        if not dockerfile.is_file():
            raise Fail("no Dockerfile in the repository and no Nim image given")
        image = builder_image(dockerfile.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        work, nimble_dir = Path(tmp) / "w", Path(tmp) / "nimble"
        work.mkdir()
        nimble_dir.mkdir()
        shutil.copy(nimble, work / nimble.name)
        if run(nimble_cmd(image, work, nimble_dir, os.getuid(), os.getgid())).returncode != 0:
            raise Fail("nimble install --depsOnly failed")
        pkgs = nimble_dir / "pkgs2"
        names = sorted(p.name for p in pkgs.iterdir() if p.is_dir()) if pkgs.is_dir() else []
        if not names:
            raise Fail("nimble installed no package")
        for n in names:
            shutil.copytree(pkgs / n, Path(out) / n)
    print("packages: " + ", ".join(names))


def cmd_deps(a):
    nimble = a.nimble == "true"
    if nimble == bool(a.script):
        raise Fail("give either a deps script or nimble-deps, not both and not neither")
    out = Path(a.dir)
    out.mkdir(parents=True, exist_ok=True)
    if nimble:
        nimble_deps(a.src, a.image, out)
    else:
        script = inside(a.src, a.script, "deps script")
        if script.suffix != ".py" or not script.is_file():
            raise Fail("the deps script must be a .py file of the repository: %r" % a.script)
        env = dict(os.environ, NIM_ANALYZER_DEPS=str(out.resolve()))
        if run([sys.executable, "-I", script], cwd=a.src, env=env).returncode != 0:
            raise Fail("%s failed" % a.script)
    if not any(p.is_dir() for p in out.iterdir()):
        raise Fail("no package was put into %s" % out)
    return 0


def cmd_run(a):
    files = projects(a.project, a.src)
    options = compiler_options(a.args, a.src)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    deps = a.deps if a.deps and Path(a.deps).is_dir() else None
    verdict = 0
    for f, base, cmd in docker_args(a.src, out, deps, files, options, os.getuid(), os.getgid()):
        code = run(cmd).returncode
        problems = check_results(out, base)
        for p in problems:
            print("FAIL: %s: %s" % (f, p), file=sys.stderr)
        if code != 0:
            print("nim-analyzer on %s: exit code %d (%s)" % (f, code, {
                1: "findings", 2: "the analysis is incomplete", 3: "internal error"}.get(code, "failed")),
                file=sys.stderr)
        verdict = max(verdict, code, 1 if problems else 0)
    return verdict


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("deps", help="put the nimble packages into a folder: the caller's script, or nimble")
    d.add_argument("--src", required=True)
    d.add_argument("--script", default="", help="a .py file of the repository")
    d.add_argument("--nimble", default="false", choices=["true", "false"],
                   help="true: nimble install --depsOnly in the Nim image")
    d.add_argument("--image", default="", help="the Nim image by digest; empty = the first FROM of the Dockerfile")
    d.add_argument("--dir", required=True)
    d.set_defaults(func=cmd_deps)
    r = sub.add_parser("run", help="analyse the project files")
    r.add_argument("--src", required=True, help="the checkout")
    r.add_argument("--project", required=True, help="project files relative to --src, separated by spaces")
    r.add_argument("--args", default="", help="compiler options: -d:X --define:X --path:DIR")
    r.add_argument("--deps", default="", help="a folder of nimble packages (each a folder), mounted read-only")
    r.add_argument("--out", required=True, help="SARIF and JUnit XML go here")
    r.set_defaults(func=cmd_run)
    return p


def main(argv):
    a = parser().parse_args(argv)
    try:
        return a.func(a)
    except (Fail, OSError, ValueError) as e:
        print("FAIL: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
