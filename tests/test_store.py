from repofix.models import Budget, Issue, RunState
from repofix.store import Store

ISSUE = Issue("me/demo", 3, "Bug", "body", "https://github.com/me/demo/issues/3", [])


def test_run_lifecycle(tmp_path):
    s = Store(tmp_path / "r.db")
    rid = s.create_run(ISSUE, "fake")
    assert s.get_run(rid)["state"] == "RECEIVED"
    s.set_state(rid, RunState.TRIAGED, "bug")
    s.add_step(rid, "fix", "read_file", {"path": "a.py"}, "contents", tokens=12)
    s.update(rid, pr_url="https://x/pr/1", prompt_tokens=100)
    run = s.get_run(rid)
    assert run["state"] == "TRIAGED" and run["pr_url"] == "https://x/pr/1"
    assert run["prompt_tokens"] == 100
    assert [e["state"] for e in s.events(rid)] == ["RECEIVED", "TRIAGED"]
    step = s.steps(rid)[0]
    assert step["tool"] == "read_file" and step["args"] == {"path": "a.py"} and step["tokens"] == 12
    assert run["finished_at"] is None


def test_terminal_state_sets_finished_at(tmp_path):
    s = Store(tmp_path / "r.db")
    rid = s.create_run(ISSUE, "fake")
    s.set_state(rid, RunState.NEEDS_HUMAN, "could not reproduce")
    run = s.get_run(rid)
    assert run["finished_at"] and run["reason"] == "could not reproduce"


def test_verified_is_final_only_when_asked(tmp_path):
    s = Store(tmp_path / "r.db")
    rid = s.create_run(ISSUE, "fake")
    s.set_state(rid, RunState.VERIFIED, "checks passed")
    assert s.get_run(rid)["finished_at"] is None
    s.set_state(rid, RunState.VERIFIED, "no-pr mode", final=True)
    assert s.get_run(rid)["finished_at"]


def test_list_runs_newest_first(tmp_path):
    s = Store(tmp_path / "r.db")
    a = s.create_run(ISSUE, "fake")
    b = s.create_run(ISSUE, "fake")
    assert [r["id"] for r in s.list_runs()] == [b, a]


def test_unknown_run_is_none(tmp_path):
    assert Store(tmp_path / "r.db").get_run(99) is None


def test_long_step_result_is_truncated(tmp_path):
    s = Store(tmp_path / "r.db")
    rid = s.create_run(ISSUE, "fake")
    s.add_step(rid, "fix", "read_file", {}, "x" * 10_000)
    assert len(s.steps(rid)[0]["result"]) <= 4100


def test_budget_exhaustion():
    b = Budget(max_tokens=10)
    assert b.exhausted() is None
    b.add_tokens(11)
    assert b.exhausted() == "max_tokens"


def test_budget_time_limit():
    b = Budget(max_minutes=0)
    assert b.exhausted() == "max_minutes"


def test_policy_json_column_migrates_old_db(tmp_path):
    import sqlite3

    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.executescript("""CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, repo TEXT NOT NULL,
        issue_number INTEGER NOT NULL, issue_url TEXT NOT NULL, title TEXT NOT NULL, model TEXT NOT NULL,
        state TEXT NOT NULL, reason TEXT, base_sha TEXT, pr_url TEXT, diff TEXT, proof_json TEXT,
        prompt_tokens INTEGER NOT NULL DEFAULT 0, completion_tokens INTEGER NOT NULL DEFAULT 0,
        started_at TEXT NOT NULL, finished_at TEXT);""")
    con.close()
    s = Store(db)
    rid = s.create_run(Issue("o/r", 1, "t", "b", "u"), "fake")
    s.update(rid, policy_json="{}")
    assert s.get_run(rid)["policy_json"] == "{}" and s.get_run(rid)["log"] == ""


def test_review_runs_and_run_for_pr_ignores_review_runs(tmp_path):
    s = Store(tmp_path / "r.db")
    parent = s.create_run(ISSUE, "fake")
    s.update(parent, pr_url="https://github.com/me/demo/pull/26")
    child = s.create_run(ISSUE, "fake", kind="review", parent_run_id=parent, review_round=1)
    s.update(child, pr_url="https://github.com/me/demo/pull/26")
    assert s.run_for_pr("me/demo", 26) == parent
    run = s.get_run(child)
    assert (run["kind"], run["parent_run_id"], run["review_round"]) == ("review", parent, 1)
    assert s.get_run(parent)["kind"] == "fix"
    assert [r["id"] for r in s.review_runs(parent)] == [child]


def test_latest_policies(tmp_path):
    s = Store(tmp_path / "r.db")
    a = s.create_run(ISSUE, "fake")
    s.update(a, policy_json='{"source": "old"}')
    b = s.create_run(ISSUE, "fake")
    s.update(b, policy_json='{"source": "new"}')
    s.create_run(ISSUE, "fake")  # no policy recorded (stopped before the clone)
    other = s.create_run(Issue("me/other", 1, "t", "b", "u"), "fake")
    s.update(other, policy_json='{"source": "x"}')
    rows = s.latest_policies()
    assert [(r["repo"], r["run_id"]) for r in rows] == [("me/demo", b), ("me/other", other)]
