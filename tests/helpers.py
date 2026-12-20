"""Shared pieces of the tests: a throw-away git repository."""
import os
import subprocess
import tempfile
from pathlib import Path

ENV = {
    "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.org",
    "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.org",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}


def git(repo, *args, env=None):
    e = dict(os.environ, **ENV)
    if env:
        e.update(env)
    return subprocess.run(["git"] + list(args), cwd=repo, env=e, check=True,
                          capture_output=True, text=True).stdout


class Repo:
    """A git repository in a temporary folder, with a fake origin/main."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name)
        git(self.path, "init", "-q", "-b", "main")

    def commit(self, message, name="file.txt", text=None):
        (self.path / name).write_text(text if text is not None else message, encoding="utf-8")
        git(self.path, "add", "--", name)
        git(self.path, "commit", "-q", "-m", message)
        return git(self.path, "rev-parse", "HEAD").strip()

    def publish_main(self):
        git(self.path, "update-ref", "refs/remotes/origin/main", "HEAD")

    def close(self):
        self._tmp.cleanup()
