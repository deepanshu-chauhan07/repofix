"""One run: issue → triage → sandbox → reproduce → fix → proof gate → draft PR."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from repofix.agent import run_loop
from repofix.executor import Executor
from repofix.github import GitHubAPI, parse_issue_url
from repofix.llm.types import LLMClient, LLMResponse, QuotaExhausted
from repofix.models import Budget, Issue, RunState
from repofix.policy import PolicyError, load_policy, policy_record
from repofix.proof import baseline, proof_gate, verify_reproduction
from repofix.prompts import FIX_SYSTEM, REPRODUCE_SYSTEM, fix_user, handoff_comment, pr_body, reproduce_user
from repofix.repomap import build_repo_map
from repofix.store import Store
from repofix.testrun import run_tests
from repofix.tools import ToolBox
from repofix.triage import classify_issue
from repofix.workspace import Workspace


@dataclass
class Deps:
    llm: LLMClient
    github: GitHubAPI
    executor_factory: Callable[[Path], Executor]
    store: Store
    runs_dir: Path
    budget_factory: Callable[[], Budget] | None = None  # None: the repo policy's budget
    open_pr: bool = True
    commit_author: tuple[str, str] | None = None


class NeedsHuman(Exception):
    """The run stopped safely; a person should take over."""


@dataclass
class CountingLLM:
    """Wraps a client and adds up its token usage."""

    inner: LLMClient
    prompt_tokens: int = 0
    completion_tokens: int = 0
    name: str = field(init=False)

    def __post_init__(self):
        self.name = self.inner.name

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        resp = self.inner.complete(messages, tools)
        self.prompt_tokens += resp.usage.prompt_tokens
        self.completion_tokens += resp.usage.completion_tokens
        return resp


def run_issue(issue_url: str, deps: Deps) -> int:
    repo, number = parse_issue_url(issue_url)
    issue: Issue = deps.github.get_issue(repo, number)
    store = deps.store
    llm = CountingLLM(deps.llm)
    run_id = store.create_run(issue, llm.name)
    started = time.monotonic()

    def on_step(phase: str):
        return lambda tool, args, result, tokens: store.add_step(run_id, phase, tool, args, result, tokens)

    try:
        label, _ = classify_issue(llm, issue)
        if label != "bug":
            raise NeedsHuman(f"triage: this looks like a {label}, not a bug report")
        store.set_state(run_id, RunState.TRIAGED, "bug")

        ws_key = f"{run_id}-{uuid.uuid4().hex[:6]}"  # unique even if the database was reset
        ws = Workspace.clone(deps.github.clone_url(repo), deps.runs_dir, ws_key, deps.github.auth_header())
        store.update(run_id, base_sha=ws.base_sha)
        branch = f"repofix/issue-{number}"
        if deps.open_pr and ws.remote_has_branch(branch):  # a new run must never replace a PR people work on
            raise NeedsHuman(f"the branch {branch} already exists, so a pull request for this issue may already be "
                             "open; request changes on it, or delete the branch to start over")
        try:
            policy, source = load_policy(ws.root, ws.base_sha)
        except PolicyError as e:
            store.update(run_id, policy_json=policy_record(None, "invalid", str(e)))
            raise NeedsHuman(f"invalid .repofix.yml: {e}") from None
        store.update(run_id, policy_json=policy_record(policy, source))
        store.append_log(run_id, f"policy: {source}")
        budget = deps.budget_factory() if deps.budget_factory else policy.make_budget()
        test_path = f"tests/test_repofix_{number}.py"
        executor = deps.executor_factory(ws.root)
        store.append_log(run_id, f"sandbox: {getattr(executor, 'image', type(executor).__name__)}")
        stable, flaky = baseline(executor, ws, policy.suite())
        store.append_log(run_id, f"baseline: {len(stable)} stable, {len(flaky)} flaky")
        if not stable:
            raise RuntimeError("baseline: no test passes on the untouched code")
        store.set_state(run_id, RunState.SANDBOX_READY, f"{len(stable)} passing tests, {len(flaky)} flaky")

        repo_map = build_repo_map(ws.root)
        repro = run_loop(llm, ToolBox(ws, executor, "reproduce", test_path, policy), REPRODUCE_SYSTEM,
                         reproduce_user(issue, repo_map, test_path), budget, on_step("reproduce"))
        ok, detail = verify_reproduction(executor, ws, test_path)
        if not ok:
            raise NeedsHuman(f"could not reproduce the bug: {detail} (agent stopped: {repro.stop_reason})")
        ws.freeze(test_path)
        store.set_state(run_id, RunState.REPRODUCED, detail)

        failing = run_tests(executor, ws.root, [test_path]).output
        fix = run_loop(llm, ToolBox(ws, executor, "fix", test_path, policy), FIX_SYSTEM,
                       fix_user(issue, repo_map, test_path, failing), budget, on_step("fix"))
        if fix.finished is None or not ws.fix_diff():
            raise NeedsHuman(f"no fix was produced (agent stopped: {fix.stop_reason})")
        store.update(run_id, diff=ws.full_diff())
        store.set_state(run_id, RunState.PATCHED, f"{len(ws.changed_files())} files changed")

        report = proof_gate(executor, ws, test_path, stable, flaky, log=lambda line: store.append_log(run_id, line),
                            policy=policy)
        store.update(run_id, proof_json=json.dumps([asdict(c) for c in report.checks]))
        if not report.passed:
            raise NeedsHuman(f"proof gate failed: {', '.join(report.failed_names())}")

        if not deps.open_pr:
            store.set_state(run_id, RunState.VERIFIED, "all proof checks passed (no PR mode)", final=True)
            return run_id
        store.set_state(run_id, RunState.VERIFIED, "all proof checks passed")

        files = ws.changed_files()
        ws.commit_branch(branch, f"Fix #{number}: {issue.title}", author=deps.commit_author)
        deps.github.push_branch(ws, repo, branch, force=False)  # fails rather than overwrite a branch made meanwhile
        minutes = (time.monotonic() - started) / 60
        body = pr_body(issue, fix.finished["summary"], fix.finished["root_cause"], report, files,
                       llm.prompt_tokens + llm.completion_tokens, minutes, flaky=sorted(flaky))
        pr_url = deps.github.open_draft_pr(repo, branch, deps.github.default_branch(repo),
                                           f"Fix #{number}: {issue.title}", body)
        deps.github.add_label(repo, number, "repofix")
        store.update(run_id, pr_url=pr_url)
        store.set_state(run_id, RunState.PR_OPEN, pr_url)
    except NeedsHuman as e:
        store.set_state(run_id, RunState.NEEDS_HUMAN, str(e))
        if deps.open_pr:
            try:
                deps.github.comment(repo, number, handoff_comment(run_id, str(e), llm.name))
                deps.github.add_label(repo, number, "needs-human")
            except Exception as gh_err:  # the run already ended safely; record and move on
                store.update(run_id, reason=f"{e} (could not comment on the issue: {type(gh_err).__name__})")
    except QuotaExhausted:
        store.set_state(run_id, RunState.FAILED, "LLM quota exhausted")
    except Exception as e:  # infrastructure failure: record it, never crash the caller
        store.set_state(run_id, RunState.FAILED, f"{type(e).__name__}: {e}"[:500])
    finally:
        store.update(run_id, prompt_tokens=llm.prompt_tokens, completion_tokens=llm.completion_tokens)
    return run_id
