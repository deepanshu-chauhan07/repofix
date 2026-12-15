import subprocess

import pytest
from helpers import make_repo

from repofix.workspace import Workspace


@pytest.fixture
def ws(tmp_path):
    src = make_repo(tmp_path, {"a.py": "x = 1\n", "tests/test_a.py": "def test_a(): pass\n"}, git=True)
    return Workspace.clone(str(src), tmp_path / "runs", 1)


def test_clone_records_base_sha(ws):
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ws.root, capture_output=True, text=True).stdout
    assert ws.base_sha == head.strip() and len(ws.base_sha) == 40
    assert ws.root.name == "ws" and ws.root.parent.name == "run-1"


def test_freeze_and_fix_diff_excludes_test(ws):
    ws.write_file("tests/test_repofix_3.py", "def test_x(): ...\n")
    ws.freeze("tests/test_repofix_3.py")
    ws.write_file("a.py", "x = 2\n")
    assert "a.py" in ws.fix_diff() and "test_repofix_3" not in ws.fix_diff()
    assert set(ws.changed_files()) == {"a.py", "tests/test_repofix_3.py"}


def test_new_source_file_is_in_fix_diff(ws):
    ws.write_file("helpers_new.py", "y = 1\n")
    assert "helpers_new.py" in ws.fix_diff()
    assert "helpers_new.py" in ws.changed_files()


def test_repofix_dir_is_ignored(ws):
    ws.write_file(".repofix/junit.xml", "<x/>")
    assert ws.fix_diff() == "" and ws.changed_files() == []


def test_without_fix_restores(ws):
    ws.write_file("tests/test_repofix_3.py", "def test_x(): ...\n")
    ws.freeze("tests/test_repofix_3.py")
    ws.write_file("a.py", "x = 2\n")
    ws.write_file("extra.py", "z = 1\n")
    with ws.without_fix():
        assert ws.read_file("a.py") == "x = 1\n"
        assert not (ws.root / "extra.py").exists()
        assert ws.frozen_intact()
    assert ws.read_file("a.py") == "x = 2\n" and ws.read_file("extra.py") == "z = 1\n"


def test_without_fix_with_no_fix_is_noop(ws):
    with ws.without_fix():
        assert ws.read_file("a.py") == "x = 1\n"


def test_frozen_tamper_detected(ws):
    ws.write_file("tests/test_repofix_3.py", "def test_x(): assert False\n")
    ws.freeze("tests/test_repofix_3.py")
    assert ws.frozen_intact()
    ws.write_file("tests/test_repofix_3.py", "def test_x(): assert True\n")
    assert not ws.frozen_intact()


def test_new_workspace_per_run(tmp_path):
    src = make_repo(tmp_path, {"a.py": "x = 1\n"}, git=True)
    w1 = Workspace.clone(str(src), tmp_path / "runs", 1)
    w2 = Workspace.clone(str(src), tmp_path / "runs", 2)
    assert w1.root != w2.root and w1.read_file("a.py") == w2.read_file("a.py")
    with pytest.raises(FileExistsError):
        Workspace.clone(str(src), tmp_path / "runs", 1)


def test_commit_branch(ws):
    ws.write_file("tests/test_repofix_3.py", "def test_x(): ...\n")
    ws.freeze("tests/test_repofix_3.py")
    ws.write_file("a.py", "x = 2\n")
    ws.write_file(".repofix/junit.xml", "<x/>")
    sha = ws.commit_branch("repofix/issue-3", "Fix x")
    out = lambda *a: subprocess.run(["git", *a], cwd=ws.root, capture_output=True, text=True).stdout.strip()
    assert out("rev-parse", "--abbrev-ref", "HEAD") == "repofix/issue-3"
    assert out("rev-parse", "HEAD") == sha
    assert out("log", "-1", "--format=%s") == "Fix x"
    assert set(out("show", "--name-only", "--format=", "HEAD").splitlines()) == {"a.py", "tests/test_repofix_3.py"}


def test_bytecode_and_caches_are_ignored(ws):
    (ws.root / "__pycache__").mkdir()
    (ws.root / "__pycache__" / "a.cpython-313.pyc").write_bytes(b"\x00")
    ws.write_file(".pytest_cache/v/x", "1")
    assert ws.fix_diff() == "" and ws.changed_files() == []


def test_full_diff_includes_frozen_test(ws):
    ws.write_file("tests/test_repofix_3.py", "def test_x(): ...\n")
    ws.freeze("tests/test_repofix_3.py")
    ws.write_file("a.py", "x = 2\n")
    full = ws.full_diff()
    assert "tests/test_repofix_3.py" in full and "a.py" in full and ".repofix" not in full


def test_host_git_ignores_planted_hooks(ws):
    # C1 defence in depth: hooks written into .git never run on the host
    marker = ws.root.parent / "hook-ran"
    hook = ws.root / ".git/hooks/pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    ws.write_file("a.py", "x = 3\n")
    ws.commit_branch("repofix/issue-9", "msg")
    assert not marker.exists()


def test_commit_author_override(tmp_path):
    from repofix.gitutil import git
    src = make_repo(tmp_path, {"a.py": "x = 1\n"}, git=True)
    ws = Workspace.clone(str(src), tmp_path / "runs", 1)
    ws.write_file("a.py", "x = 2\n")
    ws.commit_branch("repofix/issue-1", "Fix #1", author=("repofix-x[bot]", "9+repofix-x[bot]@users.noreply.github.com"))
    assert git(["log", "-1", "--format=%an <%ae>"], ws.root).strip() == \
        "repofix-x[bot] <9+repofix-x[bot]@users.noreply.github.com>"


def test_clone_branch_checkout_and_head_diff(tmp_path):
    src = make_repo(tmp_path, {"a.py": "x = 1\n"}, git=True)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=src, capture_output=True, text=True).stdout.strip()
    for args in (["checkout", "-q", "-b", "feature"], ["rm", "-q", "a.py"]):
        subprocess.run(["git", *args], cwd=src, check=True)
    (src / "b.py").write_text("y = 1\n")
    for args in (["add", "-A"], ["commit", "-qm", "feature"], ["checkout", "-q", "main"]):
        subprocess.run(["git", *args], cwd=src, check=True, capture_output=True)
    ws = Workspace.clone(str(src), tmp_path / "runs", 9, branch="feature")
    assert (ws.root / "b.py").exists() and not (ws.root / "a.py").exists()
    ws.checkout(base)
    assert (ws.root / "a.py").exists() and not (ws.root / "b.py").exists()
    ws.checkout("feature")
    assert ws.head_diff() == ""
    ws.write_file("tests/test_repofix_1.py", "def test_x(): ...\n")
    ws.freeze("tests/test_repofix_1.py")
    ws.write_file("b.py", "y = 2\n")
    ws.write_file("c.py", "z = 1\n")
    diff = ws.head_diff()
    assert "y = 2" in diff and "c.py" in diff and "test_repofix_1" not in diff
