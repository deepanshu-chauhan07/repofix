import json

import pytest

from repofix.app_auth import AppConfig
from repofix.demo import BUGS_DIR, build_demo
from repofix.executor import LocalExecutor
from repofix.github import FakeGitHub
from repofix.llm.fake import FakeLLM
from repofix.models import Issue, Job, Review, RunState
from repofix.pipeline import Deps
from repofix.store import Store
from repofix.worker import Worker, app_deps_factory, redact

REPO = "deepanshu-chauhan07/repofix-demo"
SCRIPT = json.loads((BUGS_DIR / "B01/fake_script.json").read_text())


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "r.db")


def _factory(tmp_path, store, github=None):
    """Deps for each job: the B01 fix script for fix jobs, the B01 review script for review jobs, one shared
    fake GitHub (so a review job sees the PR the fix job opened)."""
    build_demo(tmp_path / "src", ["B01"])
    title, _, body = (BUGS_DIR / "B01/issue.md").read_text().partition("\n")
    issue = Issue(REPO, 1, title.removeprefix("# "), body, f"https://github.com/{REPO}/issues/1")
    github = github or FakeGitHub({(REPO, 1): issue}, tmp_path / "src")
    seen = []

    def factory(job: Job, issue_number: int) -> Deps:
        seen.append((job.kind, issue_number))
        name = "fake_review_script.json" if job.kind == "review" else "fake_script.json"
        return Deps(llm=FakeLLM.from_json(BUGS_DIR / "B01" / name), github=github,
                    executor_factory=lambda root: LocalExecutor(), store=store, runs_dir=tmp_path / "runs",
                    commit_author=("repofix-test[bot]", "1+repofix-test[bot]@users.noreply.github.com"))
    factory.github, factory.seen = github, seen
    return factory


def test_worker_idle_returns_false(store, tmp_path):
    assert Worker(store, _factory(tmp_path, store)).run_once() is False


def test_worker_runs_fix_job_to_pr_open(store, tmp_path):
    job_id = store.enqueue(Job("fix", REPO, 1, "d1"))
    assert Worker(store, _factory(tmp_path, store)).run_once() is True
    job = next(j for j in store.jobs() if j["id"] == job_id)
    assert job["state"] == "done" and job["run_id"]
    assert store.get_run(job["run_id"])["state"] == "PR_OPEN"


def test_second_fix_job_for_active_issue_is_skipped(store, tmp_path):
    active = store.create_run(Issue(REPO, 1, "t", "b", "u"), "fake")
    store.set_state(active, RunState.TRIAGED, "bug")
    store.enqueue(Job("fix", REPO, 1, "d2"))
    Worker(store, _factory(tmp_path, store)).run_once()
    [job] = store.jobs()
    assert job["state"] == "skipped" and f"run {active} already active" in job["detail"]
    assert len(store.list_runs()) == 1


def test_finished_no_pr_run_does_not_block_new_fix(store):
    rid = store.create_run(Issue(REPO, 1, "t", "b", "u"), "fake")
    store.set_state(rid, RunState.VERIFIED, "no PR mode", final=True)
    assert store.active_run(REPO, 1) is None


def test_restart_marks_interrupted_jobs_failed(store, tmp_path):
    rid = store.create_run(Issue(REPO, 1, "t", "b", "u"), "fake")
    store.set_state(rid, RunState.PATCHED, "1 file changed")
    store.enqueue(Job("fix", REPO, 1, "d3"))
    store.claim_next_job()
    assert Worker(store, _factory(tmp_path, store)).recover() == 1
    [job] = store.jobs()
    assert job["state"] == "failed" and job["detail"] == "server restarted"
    run = store.get_run(rid)
    assert run["state"] == "FAILED" and run["reason"] == "server restarted"


def _detail(state, review_id=77, reviewer="deepanshu-chauhan07"):
    return json.dumps({"state": state, "review_id": review_id, "reviewer": reviewer})


def test_review_and_merged_jobs_update_run_state(store, tmp_path):
    rid = store.create_run(Issue(REPO, 1, "t", "b", "u"), "fake")
    store.update(rid, pr_url=f"https://github.com/{REPO}/pull/26")
    store.set_state(rid, RunState.PR_OPEN, "pr")
    finished = store.get_run(rid)["finished_at"]
    worker = Worker(store, _factory(tmp_path, store))
    store.enqueue(Job("review", REPO, 26, "d4", _detail("approved", reviewer="alice")))
    worker.run_once()
    assert store.get_run(rid)["state"] == "IN_REVIEW"
    store.enqueue(Job("merged", REPO, 26, "d5"))
    worker.run_once()
    run = store.get_run(rid)
    assert run["state"] == "MERGED" and run["finished_at"] == finished
    assert [e["state"] for e in store.events(rid)][-2:] == ["IN_REVIEW", "MERGED"]
    assert store.events(rid)[-2]["detail"] == "review: approved by alice"


def test_review_for_unknown_pr_is_skipped(store, tmp_path):
    store.enqueue(Job("review", REPO, 99, "d6", _detail("approved")))
    Worker(store, _factory(tmp_path, store)).run_once()
    assert store.jobs()[0]["state"] == "skipped"


def test_job_error_marks_failed_without_secret(store):
    def boom(job, issue_number):
        raise RuntimeError("push failed with token ghs_secret123 and Bearer abc.def")
    store.enqueue(Job("fix", REPO, 1, "d7"))
    Worker(store, boom).run_once()
    [job] = store.jobs()
    assert job["state"] == "failed" and "ghs_secret123" not in job["detail"] and "abc.def" not in job["detail"]


def test_redact():
    assert redact("x ghs_AbC123_x y gho_q Bearer tok.en z") == "x *** y *** *** z"


class StubAuth:
    def installation_token(self, repo):
        return "ghs_stub"

    def bot_identity(self):
        return ("repofix-x[bot]", "9+repofix-x[bot]@users.noreply.github.com")


def test_app_deps_factory_uses_fake_script_for_demo_issue(store, tmp_path):
    cfg = AppConfig(1, "repofix-x", "key", "s", "https://smee.io/a", model="fake")
    factory = app_deps_factory(cfg, StubAuth(), store, tmp_path / "runs")
    deps = factory(Job("fix", REPO, 1, "d8"), 1)
    assert isinstance(deps.llm, FakeLLM)
    assert deps.commit_author == ("repofix-x[bot]", "9+repofix-x[bot]@users.noreply.github.com")
    with pytest.raises(ValueError, match="no fake script for issue 6"):
        factory(Job("fix", REPO, 6, "d9"), 6)


def test_two_fix_jobs_for_same_issue_make_one_run(store, tmp_path):
    # review I1: with one worker, job 2 is claimed after run 1 finished; it must still be skipped
    store.enqueue(Job("fix", REPO, 1, "d10"))
    store.enqueue(Job("fix", REPO, 1, "d11"))
    worker = Worker(store, _factory(tmp_path, store))
    worker.run_once()
    worker.run_once()
    assert len(store.list_runs()) == 1
    assert [j["state"] for j in sorted(store.jobs(), key=lambda j: j["id"])] == ["done", "skipped"]


def test_relabel_after_finished_run_starts_new_run(store, tmp_path):
    old = store.create_run(Issue(REPO, 1, "t", "b", "u"), "fake")
    store._db.execute("UPDATE runs SET finished_at = '2026-01-01T00:00:00+00:00', state = 'PR_OPEN' WHERE id = ?",
                      (old,))
    store._db.commit()
    store.enqueue(Job("fix", REPO, 1, "d12"))
    Worker(store, _factory(tmp_path, store)).run_once()
    assert store.jobs()[0]["state"] == "done" and len(store.list_runs()) == 2


def test_worker_step_survives_store_errors(store, tmp_path, monkeypatch):
    # review minor 6 (re-graded): a database error must not kill the worker thread
    import sqlite3

    def locked():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(store, "claim_next_job", locked)
    assert Worker(store, _factory(tmp_path, store)).step() is False


def _open_pr(store, tmp_path):
    """Run the fix job for issue 1 to PR_OPEN; returns (worker, factory, parent run id)."""
    factory = _factory(tmp_path, store)
    worker = Worker(store, factory)
    store.enqueue(Job("fix", REPO, 1, "d-fix"))
    worker.run_once()
    parent = store.jobs()[0]["run_id"]
    assert store.get_run(parent)["state"] == "PR_OPEN"
    factory.github.reviews[(REPO, 101, 77)] = Review(77, "changes_requested", "Explain the rule.",
                                                     "deepanshu-chauhan07", "OWNER")
    return worker, factory, parent


def test_changes_requested_runs_review_round(store, tmp_path):
    worker, factory, parent = _open_pr(store, tmp_path)
    store.enqueue(Job("review", REPO, 101, "d-rev", _detail("changes_requested")))
    worker.run_once()
    job = store.jobs()[0]
    assert job["state"] == "done" and job["detail"] == "PR_OPEN", job["detail"]
    review_run = store.get_run(job["run_id"])
    assert review_run["kind"] == "review" and review_run["parent_run_id"] == parent
    assert store.get_run(parent)["state"] == "IN_REVIEW"
    assert store.events(parent)[-1]["detail"] == "changes requested by deepanshu-chauhan07"
    assert factory.seen[-1] == ("review", 1)  # the deps for a review job are built for the parent's issue


def test_review_after_merge_is_skipped_and_stays_merged(store, tmp_path):
    worker, _, parent = _open_pr(store, tmp_path)
    store.enqueue(Job("merged", REPO, 101, "d-m"))
    worker.run_once()
    store.enqueue(Job("review", REPO, 101, "d-rev", _detail("changes_requested")))
    worker.run_once()
    job = store.jobs()[0]
    assert job["state"] == "skipped" and "already merged" in job["detail"]
    assert store.get_run(parent)["state"] == "MERGED" and len(store.list_runs()) == 1


def test_approved_review_only_records_state(store, tmp_path):
    worker, _, parent = _open_pr(store, tmp_path)
    store.enqueue(Job("review", REPO, 101, "d-ok", _detail("approved", reviewer="alice")))
    worker.run_once()
    assert store.jobs()[0]["state"] == "done" and len(store.list_runs()) == 1
    assert store.events(parent)[-1]["detail"] == "review: approved by alice"


def test_old_plain_detail_still_handled(store, tmp_path):
    rid = store.create_run(Issue(REPO, 1, "t", "b", "u"), "fake")
    store.update(rid, pr_url=f"https://github.com/{REPO}/pull/26")
    store.set_state(rid, RunState.PR_OPEN, "pr")
    store.enqueue(Job("review", REPO, 26, "d-old", "changes_requested"))  # queued before M4
    Worker(store, _factory(tmp_path, store)).run_once()
    job = store.jobs()[0]
    assert job["state"] == "skipped" and "no review id" in job["detail"]


def test_review_skipped_by_run_review_is_reported(store, tmp_path):
    worker, factory, _ = _open_pr(store, tmp_path)
    factory.github.reviews[(REPO, 101, 77)] = Review(77, "changes_requested", "x", "mallory", "CONTRIBUTOR")
    store.enqueue(Job("review", REPO, 101, "d-rev", _detail("changes_requested")))
    worker.run_once()
    job = store.jobs()[0]
    assert job["state"] == "skipped" and "CONTRIBUTOR" in job["detail"] and len(store.list_runs()) == 1


def test_review_job_while_a_run_is_active_is_skipped(store, tmp_path):
    worker, _, parent = _open_pr(store, tmp_path)
    store.create_run(Issue(REPO, 1, "t", "b", "u"), "fake")  # still working
    store.enqueue(Job("review", REPO, 101, "d-rev", _detail("changes_requested")))
    worker.run_once()
    job = store.jobs()[0]
    assert job["state"] == "skipped" and "already active" in job["detail"]


def test_app_deps_factory_uses_fake_review_script(store, tmp_path):
    cfg = AppConfig(1, "repofix-x", "key", "s", "https://smee.io/a", model="fake")
    factory = app_deps_factory(cfg, StubAuth(), store, tmp_path / "runs")
    deps = factory(Job("review", REPO, 26, "d", "{}"), 1)
    first = deps.llm.complete([], None)
    assert first.tool_calls[0].name == "edit_file"
