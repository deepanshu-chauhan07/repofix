"""The per-repo policy (`.repofix.yml`). Validated with pydantic; every rule in it is enforced in code."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from pathlib import Path, PurePosixPath

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from repofix.gitutil import SAFE, git
from repofix.models import Budget

POLICY_FILE = ".repofix.yml"
MAX_POLICY_BYTES = 65_536
MAX_PROBLEMS = 5
_TARGET = re.compile(r"^[A-Za-z0-9_./-]+$")
_TEST_COMMAND_HELP = "test_command: only 'pytest [-q] [paths...]' is supported"


class PolicyError(ValueError):
    """An invalid policy file. The message names each problem and its field."""


def _clean_path(entry: str) -> str:
    if not isinstance(entry, str) or not entry.strip():
        raise ValueError("paths must be non-empty strings")
    e = entry.strip()
    while e.startswith("./"):
        e = e[2:]
    if not e or e.startswith(("/", "\\")) or "\\" in e:
        raise ValueError(f"{entry!r} must be a relative path with forward slashes")
    if ".." in PurePosixPath(e).parts:
        raise ValueError(f"{entry!r} must not contain '..'")
    return e


def _matches(rel: str, entry: str) -> bool:
    e = entry.rstrip("/")
    return rel == e or rel.startswith(e + "/")


def _parse_test_command(cmd: str) -> list[str]:
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        raise ValueError(_TEST_COMMAND_HELP) from None
    if tokens[:1] == ["pytest"]:
        rest = tokens[1:]
    elif tokens[:3] == ["python", "-m", "pytest"]:
        rest = tokens[3:]
    else:
        raise ValueError(_TEST_COMMAND_HELP)
    targets = []
    for t in rest:
        if t == "-q":
            continue
        if t.startswith("-") or not _TARGET.match(t) or t.startswith("/") or ".." in PurePosixPath(t).parts:
            raise ValueError(_TEST_COMMAND_HELP)
        targets.append(t)
    return targets


class BudgetPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_steps: int = Field(25, ge=1, le=200)
    max_tokens: int = Field(150_000, ge=1_000, le=2_000_000)
    max_minutes: int = Field(15, ge=1, le=120)


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed_paths: list[str] = []
    blocked_paths: list[str] = [".github/"]
    max_files_changed: int = Field(3, ge=1, le=50)
    test_command: str = "pytest -q"
    budget: BudgetPolicy = BudgetPolicy()
    review_rounds: int = Field(2, ge=0, le=5)

    @field_validator("allowed_paths", "blocked_paths")
    @classmethod
    def _paths(cls, v: list[str]) -> list[str]:
        return [_clean_path(e) for e in v]

    @field_validator("test_command")
    @classmethod
    def _command(cls, v: str) -> str:
        _parse_test_command(v)
        return v

    @property
    def test_targets(self) -> list[str]:
        return _parse_test_command(self.test_command)

    def suite(self, extra: str | None = None) -> list[str] | None:
        """Targets for a full-suite run; None means pytest's own default (the whole repo)."""
        targets = self.test_targets
        if not targets:
            return None
        return targets + [extra] if extra and extra not in targets else targets

    def refusal(self, rel: str) -> str | None:
        """Why RepoFix may not change `rel` (a repo-relative POSIX path), or None when it may."""
        if rel == POLICY_FILE:
            return "the policy file cannot be changed by RepoFix"
        for e in self.blocked_paths:
            if _matches(rel, e):
                return f"matches blocked_paths entry {e!r}"
        if self.allowed_paths and not any(_matches(rel, e) for e in self.allowed_paths):
            return "outside allowed_paths"
        return None

    def make_budget(self) -> Budget:
        b = self.budget
        return Budget(max_steps=b.max_steps, max_tokens=b.max_tokens, max_minutes=b.max_minutes)


def _summary(err: ValidationError) -> str:
    lines = []
    for e in err.errors()[:MAX_PROBLEMS]:
        loc = ".".join(str(part) for part in e["loc"] if not isinstance(part, int)) or "policy"
        msg = e["msg"].removeprefix("Value error, ")
        lines.append(msg if msg.startswith(f"{loc}:") else f"{loc}: {msg}")
    more = len(err.errors()) - MAX_PROBLEMS
    return "; ".join(lines) + (f"; and {more} more" if more > 0 else "")


def parse_policy(text: str) -> Policy:
    if len(text.encode()) > MAX_POLICY_BYTES:
        raise PolicyError("the policy file is larger than 64 KiB")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        problem = getattr(e, "problem", None) or type(e).__name__
        raise PolicyError(f"yaml: {problem}") from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise PolicyError("policy: the file must be a mapping of settings")
    try:
        return Policy.model_validate(data)
    except ValidationError as e:
        raise PolicyError(_summary(e)) from None


def load_policy(root: Path, ref: str) -> tuple[Policy, str]:
    """The policy at `ref` of the repo in `root` (never the working tree): (policy, where it came from)."""
    spec = f"{ref}:{POLICY_FILE}"
    present = subprocess.run(["git", *SAFE, "cat-file", "-e", spec], cwd=root, capture_output=True).returncode == 0
    if not present:
        return Policy(), "defaults (no .repofix.yml)"
    sha = git(["rev-parse", ref], root).strip()
    return parse_policy(git(["show", spec], root)), f"{POLICY_FILE} at {sha[:7]}"


def policy_record(policy: Policy | None, source: str, error: str | None = None) -> str:
    """The JSON kept in runs.policy_json and shown on the dashboard."""
    if policy is None:
        return json.dumps({"source": source, "error": error or ""})
    return json.dumps({"source": source, "policy": policy.model_dump()})
