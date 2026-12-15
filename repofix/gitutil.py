"""Thin git wrapper with a fallback commit identity for machines without one."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

_FALLBACK = {"name": "RepoFix", "email": "repofix@example.invalid"}
# Never run hooks or an fsmonitor program from a repo's own config on the host.
SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false"]


class GitError(RuntimeError):
    pass


def git(args: list[str], cwd: Path, pre: list[str] | None = None, check: bool = True) -> str:
    """Run `git [pre...] args...` in cwd and return stdout. `pre` holds one-shot `-c` options."""
    env = dict(os.environ)
    if not subprocess.run(["git", "config", "user.name"], cwd=cwd, capture_output=True).stdout.strip():
        env.update(GIT_AUTHOR_NAME=_FALLBACK["name"], GIT_AUTHOR_EMAIL=_FALLBACK["email"],
                   GIT_COMMITTER_NAME=_FALLBACK["name"], GIT_COMMITTER_EMAIL=_FALLBACK["email"])
    proc = subprocess.run(["git", *SAFE, *(pre or []), *args], cwd=cwd, env=env, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise GitError(f"git {args[0]} failed: {proc.stderr.strip()[-2000:]}")
    return proc.stdout
