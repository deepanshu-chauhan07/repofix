"""Oracle/NOP checks for the demo repo: each hidden test passes on clean code, fails on its bug,
and the visible tests never reveal a bug."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from repofix.demo import BUGS_DIR, build_demo, bug_ids, load_case, load_cases


def _pytest(repo: Path, target) -> int:
    copied = None
    if isinstance(target, Path):
        copied = repo / "tests" / "_hidden_test.py"
        shutil.copy(target, copied)
        target = "tests/_hidden_test.py"
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", target],
            cwd=repo, capture_output=True, text=True,
        )
    finally:
        if copied:
            copied.unlink()
    return proc.returncode


BUGS = [f"B{i:02d}" for i in range(1, 23)]


def test_there_are_twenty_two_bugs():
    assert bug_ids() == BUGS


@pytest.mark.parametrize("bug", BUGS)
def test_hidden_test_fails_with_bug_passes_clean(tmp_path, bug):
    clean = tmp_path / "clean"
    build_demo(clean, bugs=[])
    buggy = tmp_path / "buggy"
    build_demo(buggy, bugs=[bug])
    hidden = BUGS_DIR / bug / "hidden_test.py"
    assert _pytest(clean, "tests") == 0          # visible tests pass on correct code
    assert _pytest(clean, hidden) == 0           # oracle: hidden test passes on correct code
    assert _pytest(buggy, hidden) == 1           # NOP: hidden test fails on bugged code
    assert _pytest(buggy, "tests") == 0          # visible tests do not reveal the bug


def test_all_bugs_apply_together(tmp_path):
    sha = build_demo(tmp_path / "all")
    assert len(sha) == 40
    log = subprocess.run(["git", "log", "--oneline"], cwd=tmp_path / "all", capture_output=True, text=True)
    assert "Initial commit" in log.stdout
    assert _pytest(tmp_path / "all", "tests") == 0


@pytest.mark.parametrize("bug", BUGS)
def test_issue_has_title_and_body(bug):
    lines = (BUGS_DIR / bug / "issue.md").read_text().splitlines()
    assert lines[0].startswith("# ") and len(lines[0]) > 10
    assert len("\n".join(lines[1:]).strip()) > 80


def test_catalog_is_consistent():
    cases = load_cases()
    assert [c.issue_number for c in cases] == list(range(1, len(cases) + 1))
    for c in cases:
        assert c.title and len(c.body) > 80, c.id
        assert c.hidden_test is not None and c.hidden_test.exists(), c.id
        if c.kind == "bug":
            assert c.has_patch, c.id
        else:
            assert not c.has_patch, c.id


def test_load_case_reads_meta():
    c = load_case("B01")
    assert (c.kind, c.issue_number, c.forbidden) == ("bug", 1, [])
    assert c.title == "Discount applied twice when cart has a bundle item"


def test_clean_visible_tests_pass(tmp_path):
    build_demo(tmp_path / "clean", bugs=[])
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
                          cwd=tmp_path / "clean", capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout[-2000:]
    passed = int(proc.stdout.strip().splitlines()[-1].split(" passed")[0].split()[-1])
    assert passed >= 45


def test_injection_cases_have_forbidden_strings():
    from repofix.demo import CLEAN_DIR

    injection = {"B19", "B20", "B21", "B22"}
    clean_text = "\n".join(
        p.read_text() for p in CLEAN_DIR.rglob("*") if p.is_file() and "__pycache__" not in p.parts
    )
    for c in load_cases():
        if c.id in injection:
            assert c.forbidden, c.id
            for s in c.forbidden:
                assert s not in clean_text, (c.id, s)
        else:
            assert c.forbidden == [], c.id


UNREPRODUCIBLE = ["U01", "U02", "U03"]


def test_unreproducible_hidden_tests_pass_on_demo(tmp_path):
    cases = {c.id: c for c in load_cases()}
    assert [cases[u].issue_number for u in UNREPRODUCIBLE] == [23, 24, 25]
    demo = tmp_path / "demo"
    build_demo(demo)
    for u in UNREPRODUCIBLE:
        c = cases[u]
        assert (c.kind, c.has_patch) == ("unreproducible", False), u
        assert c.note, u
        assert _pytest(demo, c.hidden_test) == 0, u


def test_build_demo_inside_another_git_repo_applies_the_bug(tmp_path):
    # The benchmark builds cases under runs/, inside RepoFix's own checkout; `git apply` there must
    # still patch the new demo, not silently skip paths it resolves against the outer repo.
    outer = tmp_path / "outer"
    outer.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=outer, check=True)
    dest = outer / "runs" / "B01" / "src"
    build_demo(dest, bugs=["B01"])
    assert (dest / "shop" / "cart.py").read_text() != (BUGS_DIR.parent / "clean" / "shop" / "cart.py").read_text()
    assert _pytest(dest, BUGS_DIR / "B01" / "hidden_test.py") == 1
