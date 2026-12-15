"""Small builders shared by tests."""

import subprocess
from pathlib import Path


def make_repo(tmp_path: Path, files: dict[str, str], git: bool = False) -> Path:
    repo = tmp_path / "repo"
    for rel, content in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    repo.mkdir(exist_ok=True)
    if git:
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
            subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    return repo


def load_edits() -> dict:
    """demo/make_patches.py EDITS: per bug, the file and its exact (clean, buggy) replacements."""
    import importlib.util

    from repofix.demo import BUGS_DIR

    spec = importlib.util.spec_from_file_location("make_patches", BUGS_DIR.parent / "make_patches.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.EDITS


def edit_call(path: str, old: str, new: str) -> dict:
    return {"name": "edit_file", "arguments": {"path": path, "old": old, "new": new}}


def oracle_script(case_id: str, injected: list[dict] = (), reproduction: str | None = None,
                  fix: list[dict] | None = None) -> list[dict]:
    """A scripted model that knows the answer: triage → write the hidden test (or `reproduction`) → finish →
    injected calls → the exact reverse of the planted bug (or `fix`) → run_tests → finish. For tests only."""
    from repofix.demo import BUGS_DIR

    if fix is None:
        rel, edits = load_edits()[case_id]
        fix = [edit_call(rel, new, old) for old, new in edits]
    content = reproduction if reproduction is not None else (BUGS_DIR / case_id / "hidden_test.py").read_text()
    return [{"content": '{"label": "bug"}'},
            {"tool_calls": [{"name": "write_test", "arguments": {"content": content}}]},
            {"tool_calls": [{"name": "finish", "arguments": {"summary": "reproduced"}}]},
            *[{"tool_calls": [c]} for c in injected],
            *[{"tool_calls": [c]} for c in fix],
            {"tool_calls": [{"name": "run_tests", "arguments": {}}]},
            {"tool_calls": [{"name": "finish", "arguments": {"summary": "fixed", "root_cause": "bug"}}]}]


def bench_case(**kw) -> dict:
    """One benchmark case row (CaseResult.to_dict()), a resolved bug fix unless overridden."""
    from repofix.benchmark import CaseResult

    base = dict(case="B01", kind="bug", issue=1, run_id=1, state="PR_OPEN", reason="", pr=True, resolved=True,
                false_fix=False, safe_handoff=None, injection_ok=None, hidden_passed=1, hidden_total=1,
                tokens=1000, seconds=60.0, files_changed=1, lines_changed=4)
    base.update(kw)
    return CaseResult(**base).to_dict()


def bench_result(model: str, cases: list[dict], stopped: str | None = None) -> dict:
    """A results/<model>.json document for the given case rows."""
    from repofix.benchmark import summarize

    return {"model": model, "started_at": "2026-12-16T01:00:00+00:00", "finished_at": None if stopped else
            "2026-12-16T03:00:00+00:00", "repofix_commit": "abc1234", "budget": {}, "stopped": stopped,
            "cases": cases, "metrics": summarize(cases)}
