"""A per-run clone of the target repo: freeze the reproduction test, diff the fix, revert it."""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from repofix.gitutil import git

SCRATCH = ".repofix"


class Workspace:
    def __init__(self, root: Path, base_sha: str):
        self.root = Path(root)
        self.base_sha = base_sha
        self.frozen_path: str | None = None
        self.frozen_hash: str | None = None

    @classmethod
    def clone(cls, source: str, runs_dir: Path, run_id: int | str, auth_header: str | None = None,
              branch: str | None = None) -> Workspace:
        """Clone `source` (its default branch, or `branch`). base_sha is the checked-out commit; a review round
        sets it to the original run's pinned base afterwards."""
        dest = Path(runs_dir) / f"run-{run_id}" / "ws"
        if dest.exists():
            raise FileExistsError(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        pre = ["-c", f"http.extraHeader={auth_header}"] if auth_header else None
        git(["clone", "-q", *(["-b", branch] if branch else []), source, str(dest)], dest.parent, pre=pre)
        with open(dest / ".git" / "info" / "exclude", "a") as f:
            f.write(f"\n{SCRATCH}/\n__pycache__/\n*.pyc\n.pytest_cache/\n")
        return cls(dest, git(["rev-parse", "HEAD"], dest).strip())

    def _path(self, rel: str) -> Path:
        return self.root / rel

    def write_file(self, rel: str, content: str) -> None:
        p = self._path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)

    def read_file(self, rel: str) -> str:
        return self._path(rel).read_text()

    def _hash(self, rel: str) -> str | None:
        p = self._path(rel)
        return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None

    def freeze(self, rel: str) -> str:
        self.frozen_path = rel
        self.frozen_hash = self._hash(rel)
        return self.frozen_hash

    def frozen_intact(self) -> bool:
        return self.frozen_path is not None and self._hash(self.frozen_path) == self.frozen_hash

    def _track_new_files(self) -> None:
        git(["add", "--intent-to-add", "--all"], self.root)

    def _excludes(self) -> list[str]:
        out = [f":(exclude){SCRATCH}"]
        if self.frozen_path:
            out.append(f":(exclude){self.frozen_path}")
        return out

    def fix_diff(self, text: bool = False, since: str | None = None) -> str:
        """The fix as a patch (from `since`, default the base). text=True forces a readable diff even where
        .gitattributes says binary."""
        self._track_new_files()
        mode = "--text" if text else "--binary"
        return git(["diff", mode, "--no-ext-diff", "--no-textconv", since or self.base_sha, "--", ".",
                    *self._excludes()], self.root)

    def checkout(self, ref: str) -> None:
        git(["checkout", "-q", ref], self.root)

    def head_sha(self) -> str:
        return git(["rev-parse", "HEAD"], self.root).strip()

    def remote_has_branch(self, branch: str) -> bool:
        """Whether the clone's origin had `branch` (a full clone brings every branch as origin/<name>)."""
        out = git(["for-each-ref", "--format=%(refname)", f"refs/remotes/origin/{branch}"], self.root)
        return bool(out.strip())

    def head_diff(self) -> str:
        """Changes made since the last commit (this review round's work), without the frozen test."""
        self._track_new_files()
        return git(["diff", "HEAD", "--", ".", *self._excludes()], self.root)

    def full_diff(self) -> str:
        """The whole change for review: the fix plus the frozen reproduction test."""
        self._track_new_files()
        return git(["diff", self.base_sha, "--", ".", f":(exclude){SCRATCH}"], self.root)

    def changed_files(self, since: str | None = None) -> list[str]:
        self._track_new_files()
        out = git(["diff", "--name-only", since or self.base_sha, "--", ".", f":(exclude){SCRATCH}"], self.root)
        return [line for line in out.splitlines() if line]

    @contextmanager
    def without_fix(self) -> Iterator[None]:
        diff = self.fix_diff()
        if not diff:
            yield
            return
        with tempfile.NamedTemporaryFile("w", suffix=".patch", delete=False) as f:
            f.write(diff)
            patch = f.name
        git(["apply", "-R", patch], self.root)
        try:
            yield
        finally:
            git(["apply", patch], self.root)
            Path(patch).unlink(missing_ok=True)

    def commit_branch(self, branch: str, message: str, author: tuple[str, str] | None = None) -> str:
        """Commit everything on `branch`; `author` (name, email) applies to this one commit only."""
        git(["checkout", "-q", "-B", branch], self.root)
        git(["add", "--all"], self.root)
        pre = ["-c", f"user.name={author[0]}", "-c", f"user.email={author[1]}"] if author else None
        git(["commit", "-q", "-m", message], self.root, pre=pre)
        return git(["rev-parse", "HEAD"], self.root).strip()
