"""Core data types shared by every part of RepoFix."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal


class RunState(StrEnum):
    RECEIVED = "RECEIVED"
    TRIAGED = "TRIAGED"
    SANDBOX_READY = "SANDBOX_READY"
    REPRODUCED = "REPRODUCED"
    PATCHED = "PATCHED"
    VERIFIED = "VERIFIED"
    PR_OPEN = "PR_OPEN"
    IN_REVIEW = "IN_REVIEW"
    MERGED = "MERGED"
    NEEDS_HUMAN = "NEEDS_HUMAN"
    FAILED = "FAILED"


FINAL_STATES = {RunState.PR_OPEN, RunState.MERGED, RunState.NEEDS_HUMAN, RunState.FAILED}


@dataclass(frozen=True)
class Job:
    """Work for the worker, created from a webhook. `number` is the issue (fix) or the PR (review, merged)."""
    kind: Literal["fix", "review", "merged"]
    repo: str
    number: int
    delivery_id: str
    detail: str = ""


# Who may drive the review loop: author_association values of the repo owner, org members and collaborators.
REVIEWER_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


@dataclass(frozen=True)
class PullRequest:
    number: int
    head_ref: str
    head_sha: str
    base_ref: str
    state: str  # "open" or "closed"
    merged: bool
    url: str


@dataclass(frozen=True)
class ReviewComment:
    path: str
    line: int | None
    body: str


@dataclass(frozen=True)
class Review:
    id: int
    state: str  # lowercase: changes_requested, approved, commented, dismissed
    body: str
    author: str
    association: str
    comments: tuple[ReviewComment, ...] = ()


@dataclass
class Issue:
    repo: str  # "owner/name"
    number: int
    title: str
    body: str
    url: str
    labels: list[str] = field(default_factory=list)


@dataclass
class TestRun:
    __test__ = False  # not a pytest test class

    passed: set[str] = field(default_factory=set)
    failed: set[str] = field(default_factory=set)
    errored: set[str] = field(default_factory=set)
    assertion_failures: set[str] = field(default_factory=set)
    collection_error: bool = False
    timed_out: bool = False
    output: str = ""


@dataclass
class ProofCheck:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class ProofReport:
    checks: list[ProofCheck] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.passed for c in self.checks)

    def failed_names(self) -> list[str]:
        return [c.name for c in self.checks if not c.passed]


@dataclass
class Budget:
    max_steps: int = 25
    max_tokens: int = 150_000
    max_minutes: int = 15
    tokens_used: int = 0
    started: float = field(default_factory=time.monotonic)

    def add_tokens(self, n: int) -> None:
        self.tokens_used += n

    def exhausted(self) -> str | None:
        if self.tokens_used > self.max_tokens:
            return "max_tokens"
        if time.monotonic() - self.started >= self.max_minutes * 60:
            return "max_minutes"
        return None
