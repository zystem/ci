#!/usr/bin/env python3
"""The steps of the release workflows of zystem/ci that need logic.

Each subcommand is one step of release-library.yml, release-program.yml or
release-go.yml. Programs that Python cannot replace (git, go, gh, cosign) are
started with an argument list, never through a shell.

  check      the tag: a release tag, on the default branch, the tree clean;
             with --allowed-signers also annotated and SSH-signed by a key of that file
  go-build   build a Go program for each platform with the one command line of
             the releases, twice, and fail unless both builds are the same bytes
  go-documents  the CycloneDX SBOM (cyclonedx-gomod) and the OpenVEX document
             (govulncheck -format openvex) of a Go module, each when its tool
             version is given
  sbom-post  run a script of the caller's repository on the SPDX SBOM, then
             check that the SBOM is still an SPDX document
  include    copy files of the repository (LICENSE, ...) into the release folder
  files      resolve the patterns of the release files; write the list
  bundles    copy the attestation bundle next to each file as <file>.intoto.jsonl
  sums       write SHA256SUMS of the release files
  verify     gh attestation verify (provenance and SBOM) of every file, cosign
             verify-blob of SHA256SUMS, and the sums themselves; with
             --cyclonedx also the CycloneDX SBOM attestation
  oci-plan   turn the list of images (name@sha256:...) into a job matrix
  verify-oci gh attestation verify and cosign verify of one image
  publish    create the GitHub release with the notes and the files

Run `release.py SUBCOMMAND -h` for the arguments of each.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

# vX.Y.Z, or vX.Y.Z.W (a fourth number, as nim-bearssl uses when its C code moves), with an optional -suffix
TAG = re.compile(r"^v\d+\.\d+\.\d+(\.\d+)?(-[0-9A-Za-z][0-9A-Za-z.]*)?$")
SHA = re.compile(r"^[0-9a-f]{40}$")
BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
WORKFLOW = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
PLATFORM = re.compile(r"^[a-z0-9]+/[a-z0-9]+$")
GOVAR = re.compile(r"^[A-Za-z0-9_./-]*[A-Za-z0-9_]\.[A-Za-z_][A-Za-z0-9_]*$")
GOPKG = re.compile(r"^\.(/[A-Za-z0-9_.-]+)*$")
IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}$")
ISSUER = "https://token.actions.githubusercontent.com"
BUNDLE_SUFFIX = ".intoto.jsonl"
SUMS = "SHA256SUMS"
SUMS_SIG = "SHA256SUMS.sigstore.json"
SUMS_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def sums_names(name):
    """The names of the sums file and of its signature bundle."""
    need(SUMS_NAME, name, "sums name")
    return name, name + ".sigstore.json"
TOOLVER = re.compile(r"^v\d+\.\d+\.\d+$")
CYCLONEDX_GOMOD = "github.com/CycloneDX/cyclonedx-gomod/cmd/cyclonedx-gomod"
GOVULNCHECK = "golang.org/x/vuln/cmd/govulncheck"
CYCLONEDX_PREDICATE = "https://cyclonedx.org/bom"


class Fail(Exception):
    pass


def need(pattern, value, what):
    if not isinstance(value, str) or not pattern.match(value):
        raise Fail("%s is not valid: %r" % (what, value))
    return value


def run(cmd, **kw):
    print("+ " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=False, **kw)


def git(*args, cwd=None):
    """git with captured output; raises Fail on a non-zero exit."""
    p = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True, check=False)
    if p.returncode != 0:
        raise Fail("git %s: %s" % (" ".join(args), p.stderr.strip()))
    return p.stdout


def github_output(name, value):
    """Writes NAME=VALUE to $GITHUB_OUTPUT (a multi-line value with a random delimiter)."""
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        print("%s=%s" % (name, value))
        return
    delim = "EOF_" + secrets.token_hex(16)
    with open(path, "a", encoding="utf-8") as f:
        f.write("%s<<%s\n%s\n%s\n" % (name, delim, value, delim))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_list(path):
    files = [Path(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not files:
        raise Fail("%s lists no files" % path)
    return files


def read_optional_list(path):
    """The files of a list that may be empty (or not given)."""
    if not path:
        return []
    return [Path(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------- check

def ssh_signed(raw_tag):
    """True when the raw tag object carries an SSH signature."""
    return "-----BEGIN SSH SIGNATURE-----" in raw_tag


def changed_files(porcelain_z):
    """The paths of `git status --porcelain=v1 -z`."""
    return [entry[3:] for entry in porcelain_z.split("\0") if len(entry) > 3]


def cmd_check(a):
    need(TAG, a.tag, "tag")
    need(BRANCH, a.branch, "default branch")
    if a.ref_type != "tag":
        raise Fail("a release runs on a tag push; this run is on a %s" % a.ref_type)
    dirty = changed_files(git("status", "--porcelain=v1", "-z", "--untracked-files=all"))
    if dirty:
        raise Fail("the tree is not clean before the release: " + ", ".join(dirty[:20]))
    commit = git("rev-parse", "--verify", "--end-of-options", "refs/tags/%s^{commit}" % a.tag).strip()
    head = git("rev-parse", "--verify", "HEAD").strip()
    if commit != head:
        raise Fail("the checkout %s is not the commit %s of %s" % (head, commit, a.tag))
    p = subprocess.run(["git", "merge-base", "--is-ancestor", commit, "refs/remotes/origin/" + a.branch],
                       check=False)
    if p.returncode != 0:
        raise Fail("%s (%s) is not on the default branch %s" % (a.tag, commit, a.branch))
    print("%s is %s, on %s; the tree is clean" % (a.tag, commit, a.branch))
    if a.allowed_signers is None:
        return 0
    signers = Path(a.allowed_signers)
    if not signers.is_file() or not signers.read_text(encoding="utf-8").strip():
        raise Fail("no allowed signers file at %s" % signers)
    kind = git("cat-file", "-t", "refs/tags/" + a.tag).strip()
    if kind != "tag":
        raise Fail("%s is a lightweight tag (%s); make it with `git tag -s`" % (a.tag, kind))
    if not ssh_signed(git("cat-file", "tag", "refs/tags/" + a.tag)):
        raise Fail("%s is not signed with an SSH key (gpg.format=ssh, `git tag -s`)" % a.tag)
    p = run(["git", "-c", "gpg.format=ssh", "-c", "gpg.ssh.allowedSignersFile=" + str(signers.resolve()),
             "verify-tag", "-v", "--", a.tag])
    if p.returncode != 0:
        raise Fail("the signature of %s does not verify against %s" % (a.tag, signers))
    print("%s is annotated and signed by a key of %s" % (a.tag, signers))
    return 0


# ---------------------------------------------------------------- go-build

def go_build_args(name, main, version, commit, version_var, commit_var, out):
    ldflags = "-s -w -X %s=%s -X %s=%s" % (version_var, version, commit_var, commit)
    return ["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=" + ldflags, "-o", str(out), main]


def binary_name(name, platform):
    goos, goarch = platform.split("/")
    return "%s-%s-%s%s" % (name, goos, goarch, ".exe" if goos == "windows" else "")


def cmd_go_build(a):
    need(NAME, a.name, "name")
    need(GOPKG, a.main, "main package (./path or .)")
    need(TAG, a.version, "version")
    need(SHA, a.commit, "commit")
    need(GOVAR, a.version_var, "version variable")
    need(GOVAR, a.commit_var, "commit variable")
    platforms = a.platforms.split()
    if not platforms:
        raise Fail("no platforms")
    for p in platforms:
        need(PLATFORM, p, "platform")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, CGO_ENABLED="0", GOFLAGS="")
    with tempfile.TemporaryDirectory() as again:
        for platform in platforms:
            goos, goarch = platform.split("/")
            penv = dict(env, GOOS=goos, GOARCH=goarch)
            first = out / binary_name(a.name, platform)
            second = Path(again) / first.name
            for target in (first, second):
                p = run(go_build_args(a.name, a.main, a.version, a.commit, a.version_var, a.commit_var, target),
                        env=penv)
                if p.returncode != 0:
                    raise Fail("go build for %s failed" % platform)
            h1, h2 = sha256(first), sha256(second)
            if h1 != h2:
                raise Fail("%s is not repeatable: %s != %s" % (first.name, h1, h2))
            print("%s %s (built twice, the same bytes)" % (h1, first.name))
    return 0


# ---------------------------------------------------------------- go-documents

def cyclonedx_args(version, out):
    return ["go", "run", "%s@%s" % (CYCLONEDX_GOMOD, version), "mod", "-json", "-licenses", "-output", str(out)]


def openvex_args(version):
    return ["go", "run", "%s@%s" % (GOVULNCHECK, version), "-format", "openvex", "./..."]


def check_cyclonedx(path):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("bomFormat") != "CycloneDX" or not doc.get("specVersion"):
        raise Fail("%s is not a CycloneDX document (bomFormat, specVersion)" % path)


def check_openvex(path):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    context = doc.get("@context", "") if isinstance(doc, dict) else ""
    if not isinstance(context, str) or not context.startswith("https://openvex.dev/ns"):
        raise Fail("%s is not an OpenVEX document (@context)" % path)
    # govulncheck leaves "statements" out when it found nothing
    if not isinstance(doc.get("statements", []), list):
        raise Fail("%s: statements is not a list" % path)


def cmd_go_documents(a):
    """Run in the module. The tools run with the Go of go.mod (GOTOOLCHAIN set
    to it), so that govulncheck judges the standard library of that version."""
    need(NAME, a.name, "name")
    if a.cyclonedx_version:
        need(TOOLVER, a.cyclonedx_version, "cyclonedx-gomod version")
    if a.govulncheck_version:
        need(TOOLVER, a.govulncheck_version, "govulncheck version")
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    gover = subprocess.run(["go", "env", "GOVERSION"], capture_output=True, text=True, check=False)
    if gover.returncode != 0 or not re.fullmatch(r"go\d+\.\d+(\.\d+)?", gover.stdout.strip()):
        raise Fail("go env GOVERSION failed: %r" % gover.stdout)
    env = dict(os.environ, GOTOOLCHAIN=gover.stdout.strip(), GOFLAGS="")
    made = []
    if a.cyclonedx_version:
        target = out / ("%s.cdx.json" % a.name)
        if run(cyclonedx_args(a.cyclonedx_version, target), env=env).returncode != 0:
            raise Fail("cyclonedx-gomod failed")
        check_cyclonedx(target)
        made.append(target)
    if a.govulncheck_version:
        target = out / ("%s.openvex.json" % a.name)
        with open(target, "wb") as f:
            if run(openvex_args(a.govulncheck_version), env=env, stdout=f).returncode != 0:
                raise Fail("govulncheck -format openvex failed")
        check_openvex(target)
        made.append(target)
    with open(a.list, "a", encoding="utf-8") as f:
        for m in made:
            f.write(str(m) + "\n")
            print("made %s" % m.name)
    return 0


# ---------------------------------------------------------------- sbom-post

def caller_script(src, script):
    """The script as a path inside the caller's repository; refuses anything else."""
    root = Path(src).resolve()
    if not isinstance(script, str) or not script or script.startswith("-") or not script.endswith(".py"):
        raise Fail("sbom-post must be a .py file of the repository: %r" % script)
    p = (root / script).resolve()
    if root not in p.parents or not p.is_file():
        raise Fail("%s is not a file of the repository" % script)
    return p


def cmd_sbom_post(a):
    script = caller_script(a.src, a.script)
    sbom = Path(a.sbom).resolve()
    spdx_predicate(sbom)
    before = sha256(sbom)
    if run([sys.executable, "-I", str(script), str(sbom)], cwd=a.src).returncode != 0:
        raise Fail("%s failed" % a.script)
    predicate = spdx_predicate(sbom)
    print("%s: the SBOM is %s (%s), still %s"
          % (a.script, "changed" if sha256(sbom) != before else "unchanged", sbom.name, predicate))
    return 0


# ---------------------------------------------------------------- include / files

def cmd_include(a):
    src = Path(a.src).resolve()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in a.paths.split():
        p = (src / name).resolve()
        if src not in p.parents or not p.is_file():
            raise Fail("%s is not a file of the repository" % name)
        if (out / p.name).exists():
            raise Fail("%s is already in the release folder" % p.name)
        shutil.copy2(p, out / p.name)
        copied.append(str((out / p.name).resolve()))
        print("included %s" % name)
    Path(a.list).write_text("".join(c + "\n" for c in copied), encoding="utf-8")
    return 0


def resolve_files(directory, patterns, sums_name=SUMS):
    """Absolute paths of the release files; every pattern must match a file."""
    base = Path(directory).resolve()
    files = []
    for pattern in patterns:
        if pattern.startswith("/") or ".." in Path(pattern).parts:
            raise Fail("pattern %r must be relative to the release folder" % pattern)
        matched = sorted(Path(m).resolve() for m in glob.glob(str(base / pattern)) if Path(m).is_file())
        matched = [m for m in matched if not m.name.endswith(BUNDLE_SUFFIX) and m.name not in sums_names(sums_name)]
        if not matched:
            raise Fail("pattern %r matches no release file in %s" % (pattern, base))
        for m in matched:
            if base not in m.parents:
                raise Fail("%s is outside the release folder" % m)
            if m not in files:
                files.append(m)
    names = [f.name for f in files]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise Fail("two release files have the same name: " + ", ".join(dupes))
    return files


def cmd_files(a):
    patterns = [line.strip() for line in a.patterns.splitlines() if line.strip()]
    if not patterns:
        raise Fail("no file patterns")
    files = resolve_files(a.dir, patterns, a.sums_name)
    text = "\n".join(str(f) for f in files)
    Path(a.list).write_text(text + "\n", encoding="utf-8")
    github_output("paths", text)
    for f in files:
        print("release file: %s" % f.name)
    return 0


# ---------------------------------------------------------------- bundles / sums

def cmd_bundles(a):
    data = Path(a.bundle).read_bytes()
    if not data.strip():
        raise Fail("%s is empty" % a.bundle)
    for f in read_list(a.list):
        dest = Path(str(f) + BUNDLE_SUFFIX)
        dest.write_bytes(data)
        print("wrote %s" % dest.name)
    return 0


def sums_text(files):
    return "".join("%s  %s\n" % (sha256(f), f.name) for f in sorted(files, key=lambda p: p.name))


def cmd_sums(a):
    files = read_list(a.list) + read_optional_list(a.extra_list) + [Path(x) for x in a.extra]
    out = Path(a.dir) / sums_names(a.sums_name)[0]
    out.write_text(sums_text(files), encoding="utf-8")
    print(out.read_text(encoding="utf-8"), end="")
    return 0


# ---------------------------------------------------------------- verify

def spdx_predicate(sbom):
    version = json.loads(Path(sbom).read_text(encoding="utf-8")).get("spdxVersion", "")
    m = re.fullmatch(r"SPDX-(\d+\.\d+)", version)
    if not m:
        raise Fail("%s has no spdxVersion SPDX-x.y" % sbom)
    return "https://spdx.dev/Document/v" + m.group(1)


def identity_regexp(workflow):
    return "^" + re.escape("https://github.com/" + workflow) + "@"


def cmd_verify(a):
    need(REPO, a.repo, "repository")
    need(WORKFLOW, a.signer_workflow, "signer workflow")
    files = read_list(a.list)
    predicate = spdx_predicate(a.sbom)
    failed = []
    for f in files:
        bundle = str(f) + BUNDLE_SUFFIX
        checks = [
            ["gh", "attestation", "verify", str(f), "--repo", a.repo, "--signer-workflow", a.signer_workflow,
             "--bundle", bundle],
            ["gh", "attestation", "verify", str(f), "--repo", a.repo, "--signer-workflow", a.signer_workflow,
             "--predicate-type", predicate],
        ]
        for c in checks:
            if run(c).returncode != 0:
                failed.append(f.name)
    d = Path(a.dir)
    sums, sums_sig = sums_names(a.sums_name)
    p = run(["cosign", "verify-blob", "--bundle", str(d / sums_sig),
             "--certificate-identity-regexp", identity_regexp(a.signer_workflow),
             "--certificate-oidc-issuer", ISSUER,
             "--certificate-github-workflow-repository", a.repo, str(d / sums)])
    if p.returncode != 0:
        failed.append(sums)
    want = sums_text(files + read_optional_list(a.extra_list) + [Path(a.sbom)])
    if (d / sums).read_text(encoding="utf-8") != want:
        failed.append(sums + " content")
    if a.cyclonedx:
        check_cyclonedx(a.cyclonedx)
        for f in files:
            if run(["gh", "attestation", "verify", str(f), "--repo", a.repo, "--signer-workflow",
                    a.signer_workflow, "--predicate-type", CYCLONEDX_PREDICATE]).returncode != 0:
                failed.append(f.name + " (CycloneDX)")
    if failed:
        raise Fail("verification failed: " + ", ".join(sorted(set(failed))))
    print("verified %d file(s): provenance (bundle and API), SBOM attestation%s, signed %s"
          % (len(files), "s (SPDX and CycloneDX)" if a.cyclonedx else "", sums))
    return 0


# ---------------------------------------------------------------- oci

def parse_images(text):
    images = [line.strip() for line in text.splitlines() if line.strip()]
    for i in images:
        need(IMAGE, i, "image (name@sha256:<64 hex>)")
    if len(set(images)) != len(images):
        raise Fail("an image is listed twice")
    return [{"name": i.split("@")[0], "digest": i.split("@")[1]} for i in images]


def cmd_oci_plan(a):
    images = parse_images(a.images)
    github_output("matrix", json.dumps({"include": images}))
    github_output("any", "true" if images else "false")
    for i in images:
        print("image: %s@%s" % (i["name"], i["digest"]))
    return 0


def cmd_verify_oci(a):
    need(REPO, a.repo, "repository")
    need(WORKFLOW, a.signer_workflow, "signer workflow")
    need(IMAGE, a.image, "image")
    ok = run(["gh", "attestation", "verify", "oci://" + a.image, "--repo", a.repo,
              "--signer-workflow", a.signer_workflow]).returncode == 0
    ok = run(["cosign", "verify", "--certificate-identity-regexp", identity_regexp(a.signer_workflow),
              "--certificate-oidc-issuer", ISSUER, "--certificate-github-workflow-repository", a.repo,
              a.image], stdout=subprocess.DEVNULL).returncode == 0 and ok
    if not ok:
        raise Fail("verification of %s failed" % a.image)
    print("verified %s: provenance and cosign signature" % a.image)
    return 0


# ---------------------------------------------------------------- publish

def changelog_section(text, tag):
    """The body of the section `## <version>` (also `## v<version>`, `## [<version>]`)."""
    version = tag[1:]
    head = re.compile(r"^##\s+\[?v?%s\]?(\s|$)" % re.escape(version))
    out, on = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            on = bool(head.match(line))
            continue
        if on:
            out.append(line)
    body = "\n".join(out).strip()
    if not body:
        raise Fail("the changelog has no section for %s" % version)
    return body + "\n"


def tag_message(tag):
    return git("for-each-ref", "--format=%(contents:subject)%0a%0a%(contents:body)", "refs/tags/" + tag).strip() + "\n"


def cmd_publish(a):
    need(TAG, a.tag, "tag")
    need(REPO, a.repo, "repository")
    files = read_list(a.list) if a.list else []
    if a.with_bundles:
        files += [Path(str(f) + BUNDLE_SUFFIX) for f in files]
    files += read_optional_list(a.extra_list) + [Path(x) for x in a.extra]
    for f in files:
        if not f.is_absolute() or not f.is_file():
            raise Fail("%s is not an absolute path of a file" % f)
    images = parse_images(a.images or "")
    if a.notes == "changelog":
        notes = changelog_section(Path(a.changelog).read_text(encoding="utf-8"), a.tag)
    elif a.notes == "tag":
        notes = tag_message(a.tag)
    else:
        notes = ""
    if images:
        notes += "\n## Images\n\n" + "".join("- `%s@%s`\n" % (i["name"], i["digest"]) for i in images)
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as nf:
        nf.write(notes)
    try:
        cmd = ["gh", "release", "create", a.tag, "--repo", a.repo, "--verify-tag", "--title", a.tag,
               "--notes-file", nf.name]
        if a.notes == "generate":
            cmd.append("--generate-notes")
        cmd += ["--"] + [str(f) for f in files]
        if run(cmd).returncode != 0:
            raise Fail("gh release create failed")
    finally:
        os.unlink(nf.name)
    print("released %s with %d file(s)" % (a.tag, len(files)))
    return 0


# ---------------------------------------------------------------- main

def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="check the tag and the tree (run in the repository)")
    p.add_argument("--tag", required=True)
    p.add_argument("--ref-type", required=True)
    p.add_argument("--branch", required=True, help="the default branch")
    p.add_argument("--allowed-signers", help="require an annotated tag signed by a key of this file")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("go-build", help="build a Go program for each platform, twice")
    p.add_argument("--name", required=True)
    p.add_argument("--main", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--platforms", required=True, help="space-separated GOOS/GOARCH")
    p.add_argument("--version-var", default="main.version")
    p.add_argument("--commit-var", default="main.commit")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_go_build)

    p = sub.add_parser("go-documents", help="CycloneDX SBOM and OpenVEX of a Go module (run in the module)")
    p.add_argument("--name", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--cyclonedx-version", default="", help="cyclonedx-gomod vX.Y.Z; empty: no CycloneDX SBOM")
    p.add_argument("--govulncheck-version", default="", help="govulncheck vX.Y.Z; empty: no OpenVEX")
    p.add_argument("--list", required=True, help="the made files are added to this list")
    p.set_defaults(func=cmd_go_documents)

    p = sub.add_parser("sbom-post", help="run a script of the caller on the SBOM")
    p.add_argument("--src", required=True)
    p.add_argument("--script", required=True)
    p.add_argument("--sbom", required=True)
    p.set_defaults(func=cmd_sbom_post)

    p = sub.add_parser("include", help="copy files of the repository into the release folder")
    p.add_argument("--src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--paths", default="", help="space- or newline-separated paths in the repository")
    p.add_argument("--list", required=True, help="where to write the list of copied files (may be empty)")
    p.set_defaults(func=cmd_include)

    p = sub.add_parser("files", help="resolve the release file patterns")
    p.add_argument("--dir", required=True)
    p.add_argument("--patterns", required=True, help="newline-separated globs relative to --dir")
    p.add_argument("--list", required=True, help="where to write the list of files")
    p.add_argument("--sums-name", default=SUMS, help="the name of the sums file (default %s)" % SUMS)
    p.set_defaults(func=cmd_files)

    p = sub.add_parser("bundles", help="copy the attestation bundle next to each file")
    p.add_argument("--bundle", required=True)
    p.add_argument("--list", required=True)
    p.set_defaults(func=cmd_bundles)

    p = sub.add_parser("sums", help="write SHA256SUMS")
    p.add_argument("--dir", required=True)
    p.add_argument("--list", required=True)
    p.add_argument("--extra", nargs="*", default=[])
    p.add_argument("--extra-list", help="a list of more files (may be empty)")
    p.add_argument("--sums-name", default=SUMS, help="the name of the sums file (default %s)" % SUMS)
    p.set_defaults(func=cmd_sums)

    p = sub.add_parser("verify", help="verify every release file")
    p.add_argument("--repo", required=True)
    p.add_argument("--signer-workflow", required=True)
    p.add_argument("--list", required=True)
    p.add_argument("--sbom", required=True)
    p.add_argument("--dir", required=True)
    p.add_argument("--extra-list", help="files in SHA256SUMS that have no attestation (may be empty)")
    p.add_argument("--cyclonedx", default="", help="the CycloneDX SBOM; also verify its attestation")
    p.add_argument("--sums-name", default=SUMS, help="the name of the sums file (default %s)" % SUMS)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("oci-plan", help="the job matrix of the images")
    p.add_argument("--images", default="")
    p.set_defaults(func=cmd_oci_plan)

    p = sub.add_parser("verify-oci", help="verify one image")
    p.add_argument("--repo", required=True)
    p.add_argument("--signer-workflow", required=True)
    p.add_argument("--image", required=True)
    p.set_defaults(func=cmd_verify_oci)

    p = sub.add_parser("publish", help="create the GitHub release")
    p.add_argument("--tag", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--notes", choices=["changelog", "tag", "generate"], required=True)
    p.add_argument("--changelog", default="CHANGELOG.md")
    p.add_argument("--list")
    p.add_argument("--with-bundles", action="store_true", help="also publish <file>.intoto.jsonl of each listed file")
    p.add_argument("--extra", nargs="*", default=[])
    p.add_argument("--extra-list", help="a list of more files (may be empty)")
    p.add_argument("--images", default="")
    p.set_defaults(func=cmd_publish)
    return ap


def main(argv):
    a = parser().parse_args(argv)
    try:
        return a.func(a)
    except (Fail, OSError, ValueError) as e:
        print("FAIL: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
