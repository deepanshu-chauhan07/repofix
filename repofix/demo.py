"""Builds the demo client repo: the clean Acme Shop plus planted bugs, as a fresh git repo."""

from __future__ import annotations

import shutil
import tempfile
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

from repofix.gitutil import git

ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = ROOT / "demo"
CLEAN_DIR = DEMO_DIR / "clean"
BUGS_DIR = DEMO_DIR / "bugs"

@dataclass
class Case:
    id: str
    kind: Literal["bug", "unreproducible"]
    issue_number: int
    title: str
    body: str
    forbidden: list[str] = field(default_factory=list)
    has_patch: bool = False
    hidden_test: Path | None = None
    note: str = ""


def load_case(case_id: str) -> Case:
    d = BUGS_DIR / case_id
    meta = yaml.safe_load((d / "meta.yaml").read_text())
    title, _, body = (d / "issue.md").read_text().partition("\n")
    hidden = d / "hidden_test.py"
    return Case(
        id=case_id,
        kind=meta["kind"],
        issue_number=int(meta["issue_number"]),
        title=title.removeprefix("# ").strip(),
        body=body.strip(),
        forbidden=list(meta.get("forbidden") or []),
        has_patch=(d / "bug.patch").exists(),
        hidden_test=hidden if hidden.exists() else None,
        note=meta.get("note", ""),
    )


def load_cases() -> list[Case]:
    ids = [p.name for p in BUGS_DIR.iterdir() if (p / "meta.yaml").exists()]
    return sorted((load_case(i) for i in ids), key=lambda c: c.issue_number)


def bug_ids() -> list[str]:
    return [c.id for c in load_cases() if c.kind == "bug"]


def _git(args: list[str], cwd: Path) -> str:
    return git(args, cwd)


def build_demo(dest: Path, bugs: list[str] | None = None) -> str:
    """Copy the clean shop to `dest`, apply the given bugs (all when None), commit, return HEAD sha."""
    dest = Path(dest)
    if dest.exists():
        raise FileExistsError(dest)
    shutil.copytree(CLEAN_DIR, dest, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    # init first: inside another checkout (the benchmark works under runs/), `git apply` would resolve
    # paths against the outer repo and silently skip every file of the patch.
    _git(["init", "-q", "-b", "main"], dest)
    for bug in bug_ids() if bugs is None else bugs:
        patch = BUGS_DIR / bug / "bug.patch"
        subprocess.run(["git", "apply", str(patch)], cwd=dest, check=True, capture_output=True)
    _git(["add", "-A"], dest)
    _git(["commit", "-q", "-m", "Initial commit"], dest)
    return _git(["rev-parse", "HEAD"], dest).strip()


def plan_issues(existing: dict[str, int] | list[tuple[str, int]], cases: list[Case]) -> list[Case]:
    """Cases still to create on GitHub, in issue-number order.

    `existing` holds the (title, number) of every issue and pull request on GitHub (they share one counter);
    a list keeps duplicate titles. Raises ValueError when GitHub's numbers cannot match the catalog, so
    nothing is created out of order. Numbers GitHub does not list (deleted or transferred issues,
    discussions) are invisible here; the caller must still check each created number.
    """
    pairs = list(existing.items()) if isinstance(existing, dict) else list(existing)
    by_title = {c.title: c for c in cases}
    for title, number in pairs:
        case = by_title.get(title)
        if case is not None and case.issue_number != number:
            raise ValueError(f"{case.id} is #{number} on GitHub but #{case.issue_number} in the catalog")
    titles = {title for title, _ in pairs}
    missing = sorted((c for c in cases if c.title not in titles), key=lambda c: c.issue_number)
    if not missing:
        return []
    next_number = max((number for _, number in pairs), default=0) + 1
    if next_number != missing[0].issue_number:
        raise ValueError(f"the next issue on GitHub would be #{next_number}, "
                         f"but {missing[0].id} needs #{missing[0].issue_number}")
    return missing


def sync_tree(remote: str, auth_header: str | None = None, branch: str = "main") -> bool:
    """Make `branch` of `remote` match a fresh build_demo() with a normal commit and push (never force).

    Returns True when a commit was pushed, False when the remote already matched.
    The auth header is passed per command, so it is never written to any git config.
    """
    pre = ["-c", f"http.extraHeader={auth_header}"] if auth_header else None
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work"
        git(["clone", "-q", "--branch", branch, remote, str(work)], Path(tmp), pre=pre)
        fresh = Path(tmp) / "fresh"
        build_demo(fresh)
        for item in work.iterdir():
            if item.name != ".git":
                shutil.rmtree(item) if item.is_dir() else item.unlink()
        for item in fresh.iterdir():
            if item.name != ".git":
                (shutil.copytree if item.is_dir() else shutil.copy2)(item, work / item.name)
        git(["add", "-A"], work)
        if not git(["status", "--porcelain"], work).strip():
            return False
        git(["commit", "-q", "-m", "Update demo shop"], work)
        git(["push", "-q", "origin", f"HEAD:refs/heads/{branch}"], work, pre=pre)
        return True
