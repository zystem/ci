#!/usr/bin/env python3
"""The deb, rpm and AppImage of a program, made from the binary of the release.

Used by release-go.yml (inputs `packages`, `nfpm-config`, `appimage-dir`) and
by any caller that has a binary. Programs that Python cannot replace (git, nfpm,
appimagetool) are started with an argument list, never through a shell.

  tools   download nfpm, appimagetool and the AppImage runtime into a folder,
          each at a pinned version and checked against its pinned SHA-256
          before it is used
  build   make the packages of one binary for one architecture, twice, and
          fail unless both runs give the same bytes
  release the same for every linux binary of a release folder (the files of
          go-build), into that folder

The caller's `nfpm.yaml` says what is in the deb and the rpm. Three words in it
are replaced before nfpm runs (nfpm expands environment variables only in some
fields, not in the paths of files): ${BUILD_DIR} (a folder with the binary under
the name of the program), ${VERSION} (the tag without the v) and ${ARCH}
(amd64 or arm64). The AppImage folder has <name>.desktop and an icon
<name>.png or <name>.svg; AppRun is the one in the folder, or a link to the
binary. Every file gets the time of the commit (SOURCE_DATE_EPOCH).

A package is made from the same bytes as the binary of the archive and of the
image: the binary is copied, never built again. Run `package.py SUBCOMMAND -h`.
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

NFPM_VERSION = "2.49.2"
APPIMAGETOOL_VERSION = "1.9.1"
RUNTIME_RELEASE = "20251108"

# name -> (URL, SHA-256). The sums are the ones GitHub shows for each release asset.
PINS = {
    "nfpm": (
        "https://github.com/goreleaser/nfpm/releases/download/v%s/nfpm_%s_Linux_x86_64.tar.gz" % (NFPM_VERSION, NFPM_VERSION),
        "494554fc9105c0bcea5c5e8e6cb9b4ac155ff5b22f27501c9e9e8d8803ca1c15",
    ),
    "appimagetool": (
        "https://github.com/AppImage/appimagetool/releases/download/%s/appimagetool-x86_64.AppImage" % APPIMAGETOOL_VERSION,
        "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0",
    ),
    "runtime-x86_64": (
        "https://github.com/AppImage/type2-runtime/releases/download/%s/runtime-x86_64" % RUNTIME_RELEASE,
        "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d",
    ),
    "runtime-aarch64": (
        "https://github.com/AppImage/type2-runtime/releases/download/%s/runtime-aarch64" % RUNTIME_RELEASE,
        "00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444",
    ),
}

NAME = re.compile(r"^[a-z0-9][a-z0-9._+-]*$")
VERSION = re.compile(r"^\d+\.\d+\.\d+(\.\d+)?(-[0-9A-Za-z.]+)?$")
KINDS = ("deb", "rpm", "appimage")
ARCHES = {"amd64": "x86_64", "arm64": "aarch64"}  # the architecture of nfpm -> the one of the AppImage
MAX_DOWNLOAD = 200 * 1024 * 1024


class Fail(Exception):
    pass


def run(cmd, **kw):
    print("+ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=False, **kw)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def kinds_of(text):
    kinds = text.split()
    if not kinds:
        raise Fail("no package kinds")
    for k in kinds:
        if k not in KINDS:
            raise Fail("package kind %r is not one of %s" % (k, ", ".join(KINDS)))
    return kinds


# ---------------------------------------------------------------- tools

def fetch(url, want, dest, opener=urllib.request.urlopen):
    """Downloads url to dest; the file stays only when its SHA-256 is `want`."""
    if not url.startswith("https://"):
        raise Fail("%s is not an https URL" % url)
    dest = Path(dest)
    tmp = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    size = 0
    with opener(url, timeout=300) as r, open(tmp, "wb") as f:
        for block in iter(lambda: r.read(1 << 20), b""):
            size += len(block)
            if size > MAX_DOWNLOAD:
                tmp.unlink()
                raise Fail("%s is larger than %d bytes" % (url, MAX_DOWNLOAD))
            h.update(block)
            f.write(block)
    if h.hexdigest() != want:
        tmp.unlink()
        raise Fail("%s has SHA-256 %s, pinned %s" % (url, h.hexdigest(), want))
    os.replace(tmp, dest)


def linux_arches(platforms):
    """The architectures of the linux platforms (GOOS/GOARCH) that have packages; the others are said, not hidden."""
    arches = []
    for platform in platforms.split():
        goos, _, goarch = platform.partition("/")
        if goos != "linux":
            print("no packages for %s (not linux)" % platform)
        elif goarch not in ARCHES:
            print("no packages for %s (not %s)" % (platform, " or ".join(ARCHES)))
        elif goarch not in arches:
            arches.append(goarch)
    if not arches:
        raise Fail("packages are asked for, but no platform is linux/%s" % " or linux/".join(ARCHES))
    return arches


def cmd_tools(a):
    kinds = kinds_of(a.kinds)
    need = []
    if "deb" in kinds or "rpm" in kinds:
        need.append("nfpm")
    if "appimage" in kinds:
        need.append("appimagetool")
        for arch in linux_arches(a.platforms):
            need.append("runtime-" + ARCHES[arch])
    out = Path(a.dir)
    out.mkdir(parents=True, exist_ok=True)
    for name in need:
        url, want = PINS[name]
        dest = out / name
        if name == "nfpm":
            tgz = out / "nfpm.tar.gz"
            fetch(url, want, tgz)
            with tarfile.open(tgz) as t:
                member = t.getmember("nfpm")
                if not member.isfile():
                    raise Fail("nfpm in the archive is not a file")
                with t.extractfile(member) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            tgz.unlink()
        else:
            fetch(url, want, dest)
        dest.chmod(0o755)
        print("%s %s" % (sha256(dest), name))
    return 0


# ---------------------------------------------------------------- build

def fill(config, build_dir, version, arch):
    """The three words of nfpm.yaml (see the top of this file)."""
    return config.replace("${BUILD_DIR}", str(build_dir)).replace("${VERSION}", version).replace("${ARCH}", arch)


def commit_date(src):
    p = subprocess.run(["git", "-C", str(src), "show", "-s", "--format=%ct", "HEAD"],
                       capture_output=True, text=True, check=False)
    text = p.stdout.strip()
    if p.returncode != 0 or not text.isdigit():
        raise Fail("the date of the commit in %s: %s" % (src, p.stderr.strip() or text))
    return int(text)


def set_times(root, epoch):
    for dirpath, dirnames, filenames in os.walk(root):
        for n in dirnames + filenames:
            # a link too (AppRun): its own time, not the one of its target
            os.utime(os.path.join(dirpath, n), (epoch, epoch), follow_symlinks=False)
    os.utime(root, (epoch, epoch))


def make_nfpm(a, kind, binary_dir, out, epoch):
    config = Path(a.src) / a.nfpm_config
    if not config.is_file():
        raise Fail("nfpm config %s does not exist" % config)
    text = fill(config.read_text(encoding="utf-8"), binary_dir, a.version, a.arch)
    with tempfile.TemporaryDirectory() as tmp:
        filled = Path(tmp) / "nfpm.yaml"
        filled.write_text(text, encoding="utf-8")
        env = dict(os.environ, SOURCE_DATE_EPOCH=str(epoch), VERSION=a.version, ARCH=a.arch, BUILD_DIR=str(binary_dir))
        p = run([Path(a.tools) / "nfpm", "package", "--config", filled, "--packager", kind, "--target", out],
                cwd=a.src, env=env)
    if p.returncode != 0:
        raise Fail("nfpm %s failed" % kind)


def make_appimage(a, binary_dir, out, epoch):
    arch = ARCHES[a.arch]
    appdir_src = Path(a.src) / a.appimage_dir
    for needed in ("%s.desktop" % a.name,):
        if not (appdir_src / needed).is_file():
            raise Fail("%s is missing in %s" % (needed, appdir_src))
    icons = [i for i in ("%s.png" % a.name, "%s.svg" % a.name) if (appdir_src / i).is_file()]
    if not icons:
        raise Fail("%s.png or %s.svg is missing in %s" % (a.name, a.name, appdir_src))
    with tempfile.TemporaryDirectory() as tmp:
        appdir = Path(tmp) / (a.name + ".AppDir")
        shutil.copytree(appdir_src, appdir, symlinks=True)
        (appdir / "usr/bin").mkdir(parents=True, exist_ok=True)
        shutil.copy2(binary_dir / a.name, appdir / "usr/bin" / a.name)
        if not (appdir / "AppRun").exists():
            (appdir / "AppRun").symlink_to("usr/bin/" + a.name)
        set_times(appdir, epoch)
        target = Path(out) / ("%s-%s-%s.AppImage" % (a.name, a.version, arch))
        env = dict(os.environ, ARCH=arch, SOURCE_DATE_EPOCH=str(epoch))
        p = run([Path(a.tools) / "appimagetool", "--appimage-extract-and-run", "--no-appstream",
                 "--runtime-file", Path(a.tools) / ("runtime-" + arch), appdir, target], env=env)
    if p.returncode != 0 or not target.is_file():
        raise Fail("appimagetool failed")


def build_once(a, kinds, out):
    """The packages of one run in the folder `out`; the binary is copied, not built."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    before = {p.name for p in out.iterdir()}
    epoch = a.date if a.date is not None else commit_date(a.src)
    with tempfile.TemporaryDirectory() as tmp:
        binary_dir = Path(tmp)
        shutil.copy2(a.binary, binary_dir / a.name)
        (binary_dir / a.name).chmod(0o755)
        for kind in kinds:
            if kind == "appimage":
                make_appimage(a, binary_dir, out, epoch)
            else:
                make_nfpm(a, kind, binary_dir, out, epoch)
    made = sorted(p for p in out.iterdir() if p.is_file() and p.name not in before)
    if not made:
        raise Fail("no package was made")
    return made


def cmd_build(a):
    if not NAME.match(a.name):
        raise Fail("name is not valid: %r" % a.name)
    version = a.version[1:] if a.version.startswith("v") else a.version
    if not VERSION.match(version):
        raise Fail("version is not valid: %r" % a.version)
    a.version = version
    if a.arch not in ARCHES:
        raise Fail("architecture %r is not one of %s" % (a.arch, ", ".join(ARCHES)))
    kinds = kinds_of(a.kinds)
    if not Path(a.binary).is_file():
        raise Fail("binary %s does not exist" % a.binary)
    if a.date is not None and a.date < 0:
        raise Fail("date is negative")
    out = Path(a.out)
    first = build_once(a, kinds, out)
    with tempfile.TemporaryDirectory() as again:
        second = build_once(a, kinds, again)
        if [p.name for p in first] != [p.name for p in second]:
            raise Fail("the two runs made different files: %s and %s"
                       % ([p.name for p in first], [p.name for p in second]))
        for p, q in zip(first, second):
            if sha256(p) != sha256(q):
                raise Fail("%s is not repeatable: %s != %s" % (p.name, sha256(p), sha256(q)))
    if a.list:
        Path(a.list).write_text("".join("%s\n" % p.resolve() for p in first), encoding="utf-8")
    for p in first:
        print("%s %s (made twice, the same bytes)" % (sha256(p), p.name))
    return 0


def cmd_release(a):
    kinds_of(a.kinds)
    dist = Path(a.dist)
    for arch in linux_arches(a.platforms):
        binary = dist / ("%s-linux-%s" % (a.name, arch))
        b = argparse.Namespace(**vars(a))
        b.binary, b.arch, b.out, b.list = str(binary), arch, str(dist), ""
        b.date = None
        if cmd_build(b) != 0:
            return 1
    return 0


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("tools", help="download the pinned tools")
    t.add_argument("--dir", required=True, help="the folder of the tools")
    t.add_argument("--kinds", required=True, help="deb, rpm, appimage (separated by spaces)")
    t.add_argument("--platforms", default="linux/amd64", help="GOOS/GOARCH pairs, separated by spaces (the AppImage runtimes to get)")
    t.set_defaults(func=cmd_tools)

    b = sub.add_parser("build", help="make the packages of one binary")
    b.add_argument("--name", required=True, help="the name of the program (the file of the package)")
    b.add_argument("--binary", required=True, help="the linux binary")
    b.add_argument("--version", required=True, help="the tag (vX.Y.Z)")
    b.add_argument("--arch", required=True, choices=sorted(ARCHES))
    b.add_argument("--kinds", required=True, help="deb, rpm, appimage (separated by spaces)")
    b.add_argument("--src", required=True, help="the checkout of the program")
    b.add_argument("--nfpm-config", default="packaging/nfpm.yaml", help="relative to --src")
    b.add_argument("--appimage-dir", default="packaging/appimage", help="relative to --src")
    b.add_argument("--tools", required=True, help="the folder made by `tools`")
    b.add_argument("--out", required=True)
    b.add_argument("--date", type=int, default=None, help="SOURCE_DATE_EPOCH; default: the date of HEAD in --src")
    b.add_argument("--list", default="", help="write the paths of the files to this file")
    b.set_defaults(func=cmd_build)

    r = sub.add_parser("release", help="the packages of every linux binary of a release folder")
    r.add_argument("--name", required=True)
    r.add_argument("--version", required=True, help="the tag (vX.Y.Z)")
    r.add_argument("--platforms", required=True, help="GOOS/GOARCH pairs, separated by spaces")
    r.add_argument("--kinds", required=True)
    r.add_argument("--src", required=True)
    r.add_argument("--nfpm-config", default="packaging/nfpm.yaml")
    r.add_argument("--appimage-dir", default="packaging/appimage")
    r.add_argument("--tools", required=True)
    r.add_argument("--dist", required=True, help="the folder of the binaries <name>-linux-<arch>; the packages go there")
    r.set_defaults(func=cmd_release)
    return p


def main(argv):
    a = parser().parse_args(argv)
    try:
        return a.func(a)
    except (Fail, OSError, ValueError, tarfile.TarError) as e:
        print("FAIL: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
