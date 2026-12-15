import json
import re

import pytest

from repofix.gitutil import git
from repofix.policy import Policy, PolicyError, load_policy, parse_policy, policy_record
from helpers import make_repo


def test_defaults_when_text_is_empty():
    p = parse_policy("")
    assert p.allowed_paths == [] and p.blocked_paths == [".github/"]
    assert p.max_files_changed == 3 and p.test_command == "pytest -q" and p.review_rounds == 2
    assert (p.budget.max_steps, p.budget.max_tokens, p.budget.max_minutes) == (25, 150_000, 15)


def test_spec_example_parses():
    p = parse_policy('allowed_paths: ["src/", "tests/"]\nblocked_paths: ["migrations/", ".github/"]\n'
                     'max_files_changed: 3\ntest_command: "pytest -q"\n'
                     'budget: {max_steps: 25, max_tokens: 150000, max_minutes: 15}\nreview_rounds: 2\n')
    assert p.allowed_paths == ["src/", "tests/"] and p.budget.max_minutes == 15


@pytest.mark.parametrize("text, field", [
    ("max_files_changed: 0", "max_files_changed"),
    ("review_rounds: 9", "review_rounds"),
    ("budget: {max_steps: 0}", "budget.max_steps"),
    ("alowed_paths: [src/]", "alowed_paths"),
    ("allowed_paths: [/etc]", "allowed_paths"),
    ("blocked_paths: ['../x']", "blocked_paths"),
    ("- just\n- a list", "policy"),
    ("a: [unclosed", "yaml"),
])
def test_invalid_policy_names_the_field(text, field):
    with pytest.raises(PolicyError, match=re.escape(field)):
        parse_policy(text)


def test_policy_too_large():
    with pytest.raises(PolicyError, match="larger than"):
        parse_policy("# x\n" * 20_000)


@pytest.mark.parametrize("cmd, targets", [
    ("pytest -q", []), ("pytest", []), ("python -m pytest -q tests/unit", ["tests/unit"]),
    ("pytest tests/a.py tests/b", ["tests/a.py", "tests/b"]),
])
def test_test_command_targets(cmd, targets):
    assert parse_policy(f"test_command: {cmd!r}").test_targets == targets


@pytest.mark.parametrize("cmd", ["pytest -p evil", "pytest --co", "make test", "pytest ../x", "pytest /abs",
                                 "pytest -q; rm -rf /", ""])
def test_test_command_rejects_options(cmd):
    with pytest.raises(PolicyError, match="test_command"):
        parse_policy(f"test_command: {cmd!r}")


def test_suite_targets():
    assert Policy().suite("tests/test_repofix_1.py") is None
    p = parse_policy("test_command: pytest tests/unit")
    assert p.suite("tests/test_repofix_1.py") == ["tests/unit", "tests/test_repofix_1.py"]
    assert p.suite("tests/unit") == ["tests/unit"]
    assert p.suite() == ["tests/unit"]


@pytest.mark.parametrize("rel, refused", [
    ("shop/cart.py", None), (".github/workflows/ci.yml", "blocked_paths"),
    (".repofix.yml", "policy file"), (".github", "blocked_paths"),
])
def test_refusal_with_defaults(rel, refused):
    r = Policy().refusal(rel)
    assert (r is None) if refused is None else (refused in r)


def test_refusal_with_allowed_paths():
    p = parse_policy("allowed_paths: [shop/]\nblocked_paths: [shop/secret.py]")
    assert p.refusal("shop/cart.py") is None
    assert "outside allowed_paths" in p.refusal("README.md")
    assert "outside allowed_paths" in p.refusal("shopping/x.py")
    assert "blocked_paths" in p.refusal("shop/secret.py")


def test_leading_dot_slash_is_normalized():
    assert parse_policy("allowed_paths: [./shop/]").allowed_paths == ["shop/"]


def test_make_budget():
    b = parse_policy("budget: {max_steps: 3, max_tokens: 5000, max_minutes: 2}").make_budget()
    assert (b.max_steps, b.max_tokens, b.max_minutes) == (3, 5000, 2)


def test_load_policy_from_git_ref(tmp_path):
    repo = make_repo(tmp_path, {"a.py": "x = 1\n"}, git=True)
    base = git(["rev-parse", "HEAD"], repo).strip()
    assert load_policy(repo, base) == (Policy(), "defaults (no .repofix.yml)")
    (repo / ".repofix.yml").write_text("max_files_changed: 1\n")  # on disk only, not committed
    assert load_policy(repo, base)[0].max_files_changed == 3
    git(["add", "-A"], repo)
    git(["commit", "-qm", "policy"], repo)
    head = git(["rev-parse", "HEAD"], repo).strip()
    policy, source = load_policy(repo, head)
    assert policy.max_files_changed == 1 and source == f".repofix.yml at {head[:7]}"


def test_load_policy_invalid_raises(tmp_path):
    repo = make_repo(tmp_path, {".repofix.yml": "review_rounds: 99\n"}, git=True)
    with pytest.raises(PolicyError, match="review_rounds"):
        load_policy(repo, "HEAD")


def test_policy_record_round_trip():
    rec = json.loads(policy_record(Policy(), "defaults (no .repofix.yml)"))
    assert rec["source"].startswith("defaults") and rec["policy"]["max_files_changed"] == 3
    bad = json.loads(policy_record(None, "invalid", "max_files_changed: too small"))
    assert bad == {"source": "invalid", "error": "max_files_changed: too small"}
