"""The review loop: a maintainer requests changes on RepoFix's draft PR; RepoFix answers with one new commit.

Each round starts from the PR branch head (a person's commits included), measures the baseline at the
original pinned base commit, lets the agent change source code only, re-runs the whole proof gate and pushes
a normal commit (never forced). The frozen reproduction test is never changed by RepoFix. Rounds are limited
by the repo policy; after that a person takes over.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict

from repofix.agent import run_loop
from repofix.llm.types import QuotaExhausted
from repofix.models import REVIEWER_ASSOCIATIONS, RunState
from repofix.pipeline import CountingLLM, Deps, NeedsHuman
from repofix.policy import PolicyError, load_policy, policy_record
from repofix.proof import baseline, proof_gate
from repofix.prompts import REVIEW_SYSTEM, handoff_comment, review_reply, review_user
from repofix.tools import ToolBox
from repofix.workspace import Workspace


class ReviewSkipped(Exception):
    """The review does not start a round (closed PR, other reviewer, not a change request). No run is made."""


def run_review(repo: str, pr_number: int, review_id: int, parent_run_id: int, deps: Deps) -> int:
    store, github = deps.store, deps.github
    parent = store.get_run(parent_run_id)
    if parent is None or parent.get("kind", "fix") != "fix" or not parent.get("base_sha") or not parent.get("pr_url"):
        raise ReviewSkipped(f"run {parent_run_id} is not a RepoFix fix run with a pull request")
    pr = github.get_pull(repo, pr_number)
    if pr.merged:
        raise ReviewSkipped(f"PR #{pr_number} is already merged")
    if pr.state != "open":
        raise ReviewSkipped(f"PR #{pr_number} is closed")
    review = github.get_review(repo, pr_number, review_id)
    if review.state != "changes_requested":
        raise ReviewSkipped(f"review {review_id} is {review.state}, not a change request")
    if review.association not in REVIEWER_ASSOCIATIONS:
        raise ReviewSkipped(f"review {review_id} is by {review.author} ({review.association}); only the owner, "
                            "members and collaborators can ask RepoFix for changes")

    issue = github.get_issue(repo, parent["issue_number"])
    llm = CountingLLM(deps.llm)
    round_no = 1 + len([r for r in store.review_runs(parent_run_id) if r["state"] != RunState.FAILED])
    run_id = store.create_run(issue, llm.name, kind="review", parent_run_id=parent_run_id, review_round=round_no)
    started = time.monotonic()
    base = parent["base_sha"]
    store.update(run_id, base_sha=base, pr_url=parent["pr_url"])
    count = len(review.comments)
    store.append_log(run_id, f"review #{review.id} by {review.author}: {count} inline comment{'s' * (count != 1)}")

    def on_step(tool, args, result, tokens):
        store.add_step(run_id, "review", tool, args, result, tokens)

    try:
        ws = Workspace.clone(github.clone_url(repo), deps.runs_dir, f"{run_id}-{uuid.uuid4().hex[:6]}",
                             github.auth_header(), branch=pr.head_ref)
        ws.base_sha = base
        try:
            policy, source = load_policy(ws.root, "origin/HEAD")  # the default branch as it is now
        except PolicyError as e:
            store.update(run_id, policy_json=policy_record(None, "invalid", str(e)))
            raise NeedsHuman(f"invalid .repofix.yml: {e}") from None
        store.update(run_id, policy_json=policy_record(policy, source))
        store.append_log(run_id, f"policy: {source}")
        if round_no > policy.review_rounds:
            raise NeedsHuman(f"RepoFix has used its {policy.review_rounds} review rounds on this pull request; "
                             "a person should take over")
        budget = deps.budget_factory() if deps.budget_factory else policy.make_budget()

        executor = deps.executor_factory(ws.root)
        store.append_log(run_id, f"sandbox: {getattr(executor, 'image', type(executor).__name__)}")
        ws.checkout(base)
        stable, flaky = baseline(executor, ws, policy.suite())
        ws.checkout(pr.head_ref)
        round_start = ws.head_sha()
        store.append_log(run_id, f"baseline at {base[:7]}: {len(stable)} stable, {len(flaky)} flaky")
        if not stable:
            raise RuntimeError("baseline: no test passes on the original base commit")
        store.set_state(run_id, RunState.SANDBOX_READY, f"{len(stable)} passing tests at the base, {len(flaky)} flaky")

        test_path = f"tests/test_repofix_{issue.number}.py"
        if not (ws.root / test_path).is_file():
            raise NeedsHuman("the reproduction test is missing from the pull request branch")
        ws.freeze(test_path)

        loop = run_loop(llm, ToolBox(ws, executor, "review", test_path, policy), REVIEW_SYSTEM,
                        review_user(issue, review, ws.fix_diff(text=True), test_path), budget, on_step)
        if loop.finished and "ask_human" in loop.finished:
            raise NeedsHuman(f"the agent asked for a person: {loop.finished['ask_human']}")
        change = ws.head_diff()
        if loop.finished is None or not change:
            raise NeedsHuman(f"no change was made for the review (agent stopped: {loop.stop_reason})")
        store.update(run_id, diff=change)
        store.set_state(run_id, RunState.PATCHED, f"{len(ws.changed_files())} files changed in the PR")

        report = proof_gate(executor, ws, test_path, stable, flaky, log=lambda line: store.append_log(run_id, line),
                            policy=policy, since=round_start)
        store.update(run_id, proof_json=json.dumps([asdict(c) for c in report.checks]))
        if not report.passed:
            raise NeedsHuman(f"proof gate failed: {', '.join(report.failed_names())}")
        store.set_state(run_id, RunState.VERIFIED, "all proof checks passed")

        sha = ws.commit_branch(pr.head_ref, f"Address review on #{pr_number} (round {round_no})",
                               author=deps.commit_author)
        github.push_branch(ws, repo, pr.head_ref, force=False)
        minutes = (time.monotonic() - started) / 60
        github.comment(repo, pr_number, review_reply(round_no, policy.review_rounds, loop.finished["summary"],
                                                     report, sha, llm.prompt_tokens + llm.completion_tokens, minutes))
        store.set_state(run_id, RunState.PR_OPEN, f"pushed {sha[:7]} to PR #{pr_number}")
    except NeedsHuman as e:
        store.set_state(run_id, RunState.NEEDS_HUMAN, str(e))
        try:
            github.comment(repo, pr_number, handoff_comment(run_id, str(e), llm.name, "this pull request's review"))
            github.add_label(repo, pr_number, "needs-human")
        except Exception as gh_err:  # the run already ended safely; record and move on
            store.update(run_id, reason=f"{e} (could not comment on the pull request: {type(gh_err).__name__})")
    except QuotaExhausted:
        store.set_state(run_id, RunState.FAILED, "LLM quota exhausted")
    except Exception as e:  # infrastructure failure, a rejected push included: record it, never crash the caller
        store.set_state(run_id, RunState.FAILED, f"{type(e).__name__}: {e}"[:500])
    finally:
        store.update(run_id, prompt_tokens=llm.prompt_tokens, completion_tokens=llm.completion_tokens)
    return run_id
