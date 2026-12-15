"""Runs webhook jobs one at a time, in a background thread of the server.

A fix job runs the normal pipeline with a fresh GitHub App installation token. A "changes requested" review
runs one review round on RepoFix's own PR; other reviews and merges only record the run's new state.
Nothing here ever merges.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from repofix.app_auth import AppAuth, AppConfig
from repofix.demo import BUGS_DIR, load_cases
from repofix.executor import DockerExecutor, build_image
from repofix.github import GitHubClient, allowed_owner
from repofix.models import Job, RunState
from repofix.pipeline import Deps, run_issue
from repofix.review import ReviewSkipped, run_review
from repofix.store import Store

DepsFactory = Callable[[Job, int], Deps]  # (job, issue number)

_SECRET = re.compile(r"gh[pousr]_[A-Za-z0-9_]+|Bearer \S+")


def redact(text: str) -> str:
    """Replace anything shaped like a GitHub token or a bearer credential with ***."""
    return _SECRET.sub("***", text)


class Worker:
    def __init__(self, store: Store, deps_factory: DepsFactory, poll_seconds: float = 1.0):
        self.store = store
        self.deps_factory = deps_factory
        self.poll_seconds = poll_seconds

    def recover(self) -> int:
        """After a restart nothing is running: fail jobs and runs that were cut off."""
        count = 0
        for job in self.store.jobs(limit=10_000):
            if job["state"] == "running":
                self.store.finish_job(job["id"], "failed", "server restarted")
                count += 1
        for run_id in self.store.unfinished_runs():
            self.store.set_state(run_id, RunState.FAILED, "server restarted")
        return count

    def run_once(self) -> bool:
        job = self.store.claim_next_job()
        if job is None:
            return False
        try:
            state, detail, run_id = self._handle(Job(job["kind"], job["repo"], job["number"], job["delivery_id"],
                                                     job["detail"]), job["created_at"])
        except Exception as e:  # a job must never take the worker down
            state, detail, run_id = "failed", redact(f"{type(e).__name__}: {e}")[:500], None
        self.store.finish_job(job["id"], state, detail, run_id)
        return True

    def _handle(self, job: Job, created_at: str) -> tuple[str, str, int | None]:
        if job.kind == "fix":
            # A run that was still working when this event arrived already covers it (duplicate label events,
            # or the label RepoFix itself adds at the end of a CLI run).
            active = self.store.active_run(job.repo, job.number, since=created_at)
            if active is not None:
                return "skipped", f"run {active} already active when this event arrived", active
            run_id = run_issue(f"https://github.com/{job.repo}/issues/{job.number}",
                               self.deps_factory(job, job.number))
            return "done", str(self.store.get_run(run_id)["state"]), run_id
        run_id = self.store.run_for_pr(job.repo, job.number)
        if run_id is None:
            return "skipped", f"no RepoFix run for PR #{job.number}", None
        if job.kind == "merged":
            self.store.set_state(run_id, RunState.MERGED, "merged by a person")
            return "done", job.kind, run_id
        return self._review(job, run_id)

    def _review(self, job: Job, parent_id: int) -> tuple[str, str, int | None]:
        try:
            info = json.loads(job.detail)
        except ValueError:  # jobs queued before M4 carried only the review state
            info = {"state": job.detail, "review_id": None, "reviewer": "?"}
        state, reviewer, review_id = info.get("state", ""), info.get("reviewer", "?"), info.get("review_id")
        parent = self.store.get_run(parent_id)
        if parent["state"] == RunState.MERGED:
            return "skipped", f"PR #{job.number} is already merged", parent_id
        if state != "changes_requested":
            self.store.set_state(parent_id, RunState.IN_REVIEW, f"review: {state} by {reviewer}")
            return "done", job.kind, parent_id
        if not review_id:
            return "skipped", "no review id in the job", parent_id
        # Only a run still working blocks a round. (Duplicate deliveries of one review are dropped at the webhook.)
        active = self.store.active_run(job.repo, parent["issue_number"])
        if active is not None:
            return "skipped", f"run {active} already active when this review arrived", active
        self.store.set_state(parent_id, RunState.IN_REVIEW, f"changes requested by {reviewer}")
        try:
            run_id = run_review(job.repo, job.number, int(review_id), parent_id,
                                self.deps_factory(job, parent["issue_number"]))
        except ReviewSkipped as e:
            return "skipped", str(e), parent_id
        return "done", str(self.store.get_run(run_id)["state"]), run_id

    def step(self) -> bool:
        """One loop turn that never raises: a store error is reported and retried later."""
        try:
            return self.run_once()
        except Exception as e:  # e.g. "database is locked" while another process writes
            print(f"worker: {redact(f'{type(e).__name__}: {e}')[:300]}; retrying")
            return False

    def start(self) -> threading.Thread:
        def loop() -> None:
            try:
                self.recover()
            except Exception as e:
                print(f"worker: recovery failed: {redact(str(e))[:300]}")
            while True:
                if not self.step():
                    time.sleep(self.poll_seconds)

        thread = threading.Thread(target=loop, name="repofix-worker", daemon=True)
        thread.start()
        return thread


def _fake_script(repo: str, number: int, kind: Literal["fix", "review"] = "fix") -> Path:
    name = "fake_review_script.json" if kind == "review" else "fake_script.json"
    if repo == f"{allowed_owner()}/repofix-demo":
        for case in load_cases():
            script = BUGS_DIR / case.id / name
            if case.issue_number == number and script.exists():
                return script
    raise ValueError(f"no fake script for issue {number}" + (" (review)" if kind == "review" else ""))


def app_deps_factory(config: AppConfig, auth: AppAuth, store: Store, runs_dir: Path) -> DepsFactory:
    """Deps for one job: a fresh installation token, the Docker sandbox and the configured model."""
    from repofix.llm.config import make_client

    def factory(job: Job, issue_number: int) -> Deps:
        kind = "review" if job.kind == "review" else "fix"
        script = _fake_script(job.repo, issue_number, kind) if config.model == "fake" else None
        llm = make_client(config.model, script)
        token = auth.installation_token(job.repo)
        return Deps(llm=llm, github=GitHubClient(token),
                    executor_factory=lambda root: DockerExecutor(build_image(root)),
                    store=store, runs_dir=runs_dir, commit_author=auth.bot_identity())
    return factory
