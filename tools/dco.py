#!/usr/bin/env python3
"""Checks that every commit of a pull request has a "Signed-off-by:" line
(the Developer Certificate of Origin). Commits by bots are exempt.

usage: dco.py BASE HEAD     the commits of BASE..HEAD of the repository in the current folder

Exit code 0: every commit is signed off; 1: some are not; 2: bad usage.
"""
import re
import subprocess
import sys

sys.dont_write_bytecode = True

SIGNED = re.compile(r"^Signed-off-by: .+ <[^<>@\s]+@[^<>\s]+>$", re.MULTILINE)
SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


def unsigned(commits):
    """commits: (sha, author, message). The shas without a sign-off, bots excepted."""
    return [sha for sha, author, message in commits
            if not author.endswith("[bot]") and not SIGNED.search(message)]


def parse_log(out):
    """Splits `git log --format=%H%x00%an%x00%B%x00%x01` into (sha, author, message)."""
    commits = []
    for chunk in out.split("\x01"):
        chunk = chunk.strip("\n")
        if not chunk:
            continue
        sha, author, message, _ = chunk.split("\x00", 3)
        commits.append((sha, author, message))
    return commits


def read_commits(base, head):
    out = subprocess.run(
        ["git", "log", "--format=%H%x00%an%x00%B%x00%x01", "--end-of-options", base + ".." + head],
        capture_output=True, text=True, check=True).stdout
    return parse_log(out)


def main(argv):
    if len(argv) != 2 or not all(SHA.match(a) for a in argv):
        print(__doc__, file=sys.stderr)
        return 2
    commits = read_commits(argv[0], argv[1])
    bad = unsigned(commits)
    print("%d commit(s) checked, %d without Signed-off-by" % (len(commits), len(bad)))
    for sha in bad:
        print("no Signed-off-by line: " + sha)
    if bad:
        print("add it with `git commit -s --amend` (or `git rebase --signoff BASE`) and push again")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
