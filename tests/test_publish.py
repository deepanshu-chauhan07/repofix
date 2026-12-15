import subprocess

import pytest

from repofix.demo import build_demo, load_cases, plan_issues, sync_tree

CASES = load_cases()
TITLES = {c.issue_number: c.title for c in CASES}


def _existing(numbers):
    return {TITLES[n]: n for n in numbers}


def test_plan_issues_skips_existing_and_keeps_order():
    planned = plan_issues(_existing(range(1, 6)), CASES)
    assert [c.issue_number for c in planned] == list(range(6, 26))
    assert planned[0].id == "B06" and planned[-1].id == "U03"


def test_plan_issues_nothing_left():
    assert plan_issues(_existing(range(1, 26)), CASES) == []


def test_plan_issues_empty_repo_plans_everything():
    assert [c.issue_number for c in plan_issues({}, CASES)] == list(range(1, 26))


def test_plan_issues_stops_on_number_mismatch():
    existing = _existing([1, 2, 4, 5])
    existing[TITLES[3]] = 7
    with pytest.raises(ValueError, match="#7"):
        plan_issues(existing, CASES)


def test_plan_issues_stops_when_next_number_is_taken():
    existing = _existing(range(1, 6))
    existing["Question about delivery times"] = 6
    with pytest.raises(ValueError, match="#7"):
        plan_issues(existing, CASES)


def test_plan_issues_stops_on_gap():
    # cases 1-5 exist but case 3 is missing: GitHub would give it #6
    with pytest.raises(ValueError):
        plan_issues(_existing([1, 2, 4, 5]), CASES)


def _bare_remote(tmp_path, bugs):
    src = tmp_path / "old"
    build_demo(src, bugs)
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(src), str(remote)], check=True)
    return remote


def _log(remote):
    return subprocess.run(["git", "log", "--format=%s", "main"], cwd=remote, capture_output=True, text=True).stdout.split("\n")


def test_sync_tree_commits_new_demo_without_force(tmp_path):
    remote = _bare_remote(tmp_path, ["B01"])
    assert sync_tree(str(remote)) is True
    log = _log(remote)
    assert log[:2] == ["Update demo shop", "Initial commit"]          # history kept: a normal push
    shipping = subprocess.run(["git", "show", "main:shop/shipping.py"], cwd=remote,
                              capture_output=True, text=True).stdout
    assert "sorted(RATES, reverse=True)" in shipping                     # B06 is now planted


def test_sync_tree_no_change_makes_no_commit(tmp_path):
    remote = _bare_remote(tmp_path, None)
    assert sync_tree(str(remote)) is False
    assert _log(remote)[0] == "Initial commit"


def test_plan_issues_counts_duplicate_titles():
    # review I4: B05's title filed again as #6 must not let B06 be created as #7
    existing = [(TITLES[n], n) for n in range(1, 6)] + [(TITLES[5], 6)]
    with pytest.raises(ValueError):
        plan_issues(existing, CASES)


def _load_publish(monkeypatch, repo_exists, plan_error=False):
    import importlib.util
    import sys
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "publish_demo", Path(__file__).resolve().parents[1] / "scripts" / "publish_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    calls = []

    def fake_gh(*args, check=True):
        calls.append(args)
        rc = 0 if (args[:2] != ("repo", "view") or repo_exists) else 1
        stdout = "[]" if args[1:2] == ("list",) else ""
        return subprocess.CompletedProcess(args, rc, stdout, "")

    monkeypatch.setattr(mod, "gh", fake_gh)
    monkeypatch.setattr(mod, "preflight", lambda repo: "tok")
    monkeypatch.setattr(mod, "build_demo", lambda dest: None)
    monkeypatch.setattr(mod, "sync_code", lambda repo, token: calls.append(("SYNC",)) or True)
    if plan_error:
        def boom(existing, cases):
            raise ValueError("numbers do not match")
        monkeypatch.setattr(mod, "plan_issues", boom)
    else:
        monkeypatch.setattr(mod, "plan_issues", lambda existing, cases: [])
    return mod, calls


def test_publish_checks_issue_plan_before_pushing(monkeypatch):
    # review minor 1 (re-graded): nothing is pushed when the issue numbers cannot match
    mod, calls = _load_publish(monkeypatch, repo_exists=True, plan_error=True)
    with pytest.raises((ValueError, SystemExit)):
        mod.publish_demo()
    assert ("SYNC",) not in calls
    assert not any(c[:2] == ("label", "create") for c in calls)


def test_publish_creates_private_repo_by_default(monkeypatch):
    # review minor 3 (re-graded): the demo repo stays private
    mod, calls = _load_publish(monkeypatch, repo_exists=False)
    mod.publish_demo()
    create = next(c for c in calls if c[:2] == ("repo", "create"))
    assert "--private" in create and "--public" not in create
