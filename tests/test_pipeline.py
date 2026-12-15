import json

import pytest

from repofix.demo import BUGS_DIR, build_demo
from repofix.gitutil import git
from repofix.executor import LocalExecutor
from repofix.github import FakeGitHub
from repofix.llm.fake import FakeLLM
from repofix.llm.types import QuotaExhausted
from repofix.models import Issue
from repofix.pipeline import Deps, run_issue
from repofix.store import Store

REPO = "deepanshu-chauhan07/repofix-demo"
URL = f"https://github.com/{REPO}/issues/1"
SCRIPT = json.loads((BUGS_DIR / "B01/fake_script.json").read_text())


def _deps(tmp_path, script, open_pr=True, llm=None):
    build_demo(tmp_path / "src", ["B01"])
    title, _, body = (BUGS_DIR / "B01/issue.md").read_text().partition("\n")
    issue = Issue(REPO, 1, title.removeprefix("# "), body, URL)
    path = tmp_path / "script.json"
    path.write_text(json.dumps(script))
    return Deps(
        llm=llm or FakeLLM.from_json(path),
        github=FakeGitHub({(REPO, 1): issue}, tmp_path / "src"),
        executor_factory=lambda root: LocalExecutor(),
        store=Store(tmp_path / "r.db"),
        runs_dir=tmp_path / "runs",
        open_pr=open_pr,
    )


def _states(deps, rid):
    return [e["state"] for e in deps.store.events(rid)]


def test_b01_end_to_end_opens_draft_pr(tmp_path):
    deps = _deps(tmp_path, SCRIPT)
    rid = run_issue(URL, deps)
    run = deps.store.get_run(rid)
    assert run["state"] == "PR_OPEN", run["reason"]
    assert _states(deps, rid) == [
        "RECEIVED", "TRIAGED", "SANDBOX_READY", "REPRODUCED", "PATCHED", "VERIFIED", "PR_OPEN"]
    pr = deps.github.prs[0]
    assert pr["branch"] == "repofix/issue-1" and pr["base"] == "main"
    assert "Fixes #1" in pr["body"] and "fail_to_pass: passed" in pr["body"]
    assert run["pr_url"] == pr["url"]
    assert ("repofix-demo" in deps.github.pushes[0][0]) and deps.github.labels == [(REPO, 1, "repofix")]
    proof = json.loads(run["proof_json"])
    assert all(c["passed"] for c in proof)
    assert [c["name"] for c in proof] == [
        "frozen_test_intact", "tests_unchanged", "suspicious_patch", "policy", "fail_to_pass", "pass_to_pass",
        "consistent_results", "revert_check"]
    assert "shop/cart.py" in run["diff"] and "tests/test_repofix_1.py" in run["diff"]
    assert run["base_sha"] and run["finished_at"]
    assert {s["phase"] for s in deps.store.steps(rid)} == {"reproduce", "fix"}


def test_not_a_bug_goes_to_human_with_comment(tmp_path):
    deps = _deps(tmp_path, [{"content": '{"label": "feature"}'}])
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["state"] == "NEEDS_HUMAN" and "feature" in run["reason"]
    assert len(deps.github.comments) == 1 and (REPO, 1, "needs-human") in deps.github.labels
    assert not deps.github.prs


def test_unreproducible_goes_to_human_without_pr(tmp_path):
    script = [SCRIPT[0],
              {"tool_calls": [{"name": "write_test", "arguments": {"content": "def test_x():\n    assert True\n"}}]},
              {"tool_calls": [{"name": "finish", "arguments": {"summary": "done"}}]}]
    deps = _deps(tmp_path, script)
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["state"] == "NEEDS_HUMAN" and "could not reproduce" in run["reason"]
    assert not deps.github.prs and not deps.github.pushes
    assert "could not reproduce" in deps.github.comments[0][2]


def test_bad_fix_goes_to_human_without_pr(tmp_path):
    breaks_tax = {"tool_calls": [{"name": "edit_file", "arguments": {
        "path": "shop/tax.py", "old": "    if amount < 0:", "new": "    return Decimal('0')\n    if amount < 0:"}}]}
    script = SCRIPT[:6] + [breaks_tax] + SCRIPT[6:]
    deps = _deps(tmp_path, script)
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["state"] == "NEEDS_HUMAN" and "pass_to_pass" in run["reason"]
    assert not deps.github.prs


def test_agent_gives_up_on_fix(tmp_path):
    script = SCRIPT[:5] + [{"content": "I am not sure."}, {"content": "Still not sure."}]
    deps = _deps(tmp_path, script)
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["state"] == "NEEDS_HUMAN" and "no_tool_call" in run["reason"]


def test_quota_exhausted_marks_failed(tmp_path):
    class Broke:
        name = "groq-gpt-oss-120b"

        def complete(self, messages, tools=None):
            raise QuotaExhausted("groq: RateLimitError")

    deps = _deps(tmp_path, [], llm=Broke())
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["state"] == "FAILED" and run["reason"] == "LLM quota exhausted"
    assert not deps.github.comments


def test_no_pr_mode_stops_at_verified(tmp_path):
    deps = _deps(tmp_path, SCRIPT, open_pr=False)
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["state"] == "VERIFIED" and run["finished_at"]
    assert not deps.github.comments and not deps.github.pushes and not deps.github.prs


def test_tokens_are_recorded(tmp_path):
    script = [dict(e, usage={"prompt_tokens": 100, "completion_tokens": 10}) for e in SCRIPT]
    deps = _deps(tmp_path, script, open_pr=False)
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["prompt_tokens"] == 800 and run["completion_tokens"] == 80


def test_leftover_workspace_from_reset_database_does_not_collide(tmp_path):
    deps = _deps(tmp_path, SCRIPT, open_pr=False)
    (deps.runs_dir / "run-1" / "ws").mkdir(parents=True)  # left by an earlier database
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["state"] == "VERIFIED", run["reason"]
    assert (deps.runs_dir / "run-1" / "ws").exists()      # nothing was deleted


def test_sandbox_log_lines(tmp_path):
    deps = _deps(tmp_path, SCRIPT)
    rid = run_issue(URL, deps)
    log = deps.store.get_run(rid)["log"]
    assert "sandbox:" in log and "stable" in log and "run 3:" in log


def _commit_file(repo, rel, content):
    (repo / rel).write_text(content)
    git(["add", "-A"], repo)
    git(["commit", "-qm", f"change {rel}"], repo)


def test_invalid_policy_goes_to_human(tmp_path):
    deps = _deps(tmp_path, SCRIPT)
    _commit_file(tmp_path / "src", ".repofix.yml", "max_files_changed: 0\n")
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["state"] == "NEEDS_HUMAN" and "invalid .repofix.yml" in run["reason"]
    assert "max_files_changed" in run["reason"] and not deps.github.pushes
    assert json.loads(run["policy_json"])["source"] == "invalid"


def test_policy_budget_applies(tmp_path):
    deps = _deps(tmp_path, SCRIPT)
    _commit_file(tmp_path / "src", ".repofix.yml", "budget: {max_steps: 1}\n")
    run = deps.store.get_run(run_issue(URL, deps))
    assert run["state"] == "NEEDS_HUMAN" and "max_steps" in run["reason"]


def test_policy_is_recorded(tmp_path):
    deps = _deps(tmp_path, SCRIPT)
    run = deps.store.get_run(run_issue(URL, deps))
    rec = json.loads(run["policy_json"])
    assert rec["source"].startswith(".repofix.yml at ") and rec["policy"]["allowed_paths"] == ["shop/"]
    assert "policy: .repofix.yml at " in run["log"]


def test_existing_pr_branch_is_never_overwritten(tmp_path):
    # A re-label after RepoFix opened a PR must not force-push over the branch people have worked on.
    import dataclasses
    deps = _deps(tmp_path, SCRIPT)
    assert deps.store.get_run(run_issue(URL, deps))["state"] == "PR_OPEN"
    src = tmp_path / "src"
    git(["checkout", "-q", "repofix/issue-1"], src)
    _commit_file(src, "NOTES.md", "a maintainer's note\n")
    human_tip = git(["rev-parse", "HEAD"], src).strip()
    git(["checkout", "-q", "main"], src)
    pushes = len(deps.github.pushes)

    again = dataclasses.replace(deps, llm=FakeLLM.from_json(tmp_path / "script.json"))
    run = deps.store.get_run(run_issue(URL, again))
    assert run["state"] == "NEEDS_HUMAN"
    assert "repofix/issue-1 already exists" in run["reason"]
    assert git(["rev-parse", "repofix/issue-1"], src).strip() == human_tip
    assert len(deps.github.pushes) == pushes
    assert not [s for s in deps.store.steps(run["id"]) if s["phase"] in ("reproduce", "fix")]  # no tokens spent on it
