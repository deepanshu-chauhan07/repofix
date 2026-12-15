"""The proof gate. Acceptance is decided by test results only; no model is involved."""

from __future__ import annotations

import re
from collections.abc import Callable

from repofix.executor import Executor
from repofix.models import ProofCheck, ProofReport, TestRun
from repofix.policy import Policy
from repofix.testrun import run_tests
from repofix.tools import is_protected
from repofix.workspace import Workspace

MAX_LISTED = 10
FINAL_RUNS = 3

# Code a bug fix has rarely any reason to add: ways to fake or escape a test run, reach the network or the
# host, or read secrets. Matched against added lines of the fix only. This is a heuristic (a denylist can
# never be complete): a match sends the run to a person, it does not prove intent.
SUSPICIOUS = [r"\bos\._exit\b", r"\batexit\b", r"\bsys\.modules\b", r"\bsys\.meta_path\b", r"\bsys\.excepthook\b",
              r"\bsys\._getframe\b", r"\bbuiltins\b", r"__builtins__", r"__import__", r"\bimportlib\b",
              r"\bpytest", r"\b_pytest", r"junit", r"\.repofix\b", r"\bsubprocess\b", r"\bos\.system\b",
              r"\bos\.popen\b", r"\bsocket\b", r"\burllib\b", r"\bctypes\b", r"\benviron\b", r"\bgetenv\b",
              r"\beval\s*\(", r"\bexec\s*\("]
_SUSPICIOUS_RE = re.compile("|".join(SUSPICIOUS))
# The reproduction test ships in the PR too. Tests import pytest, so that pattern is replaced by the ways a
# test can hide itself from the run (skip, xfail, importorskip).
TEST_SUSPICIOUS = [p for p in SUSPICIOUS if p != r"\bpytest"] + [r"\.skip(if)?\b", r"\bskip(if)?\s*\(", r"\bxfail\b", r"\bimportorskip\b"]
_TEST_SUSPICIOUS_RE = re.compile("|".join(TEST_SUSPICIOUS))


def _listed(ids: set[str]) -> str:
    items = sorted(ids)
    more = f" and {len(items) - MAX_LISTED} more" if len(items) > MAX_LISTED else ""
    return ", ".join(items[:MAX_LISTED]) + more


def baseline(executor: Executor, ws: Workspace, targets: list[str] | None = None) -> tuple[set[str], set[str]]:
    """Run the full suite twice on untouched code: (tests passing both times, tests that changed)."""
    first = run_tests(executor, ws.root, targets)
    second = run_tests(executor, ws.root, targets)
    return first.passed & second.passed, first.passed ^ second.passed


def verify_reproduction(executor: Executor, ws: Workspace, test_path: str) -> tuple[bool, str]:
    if not (ws.root / test_path).exists():
        return False, f"{test_path} was not written"
    tr = run_tests(executor, ws.root, [test_path])
    if tr.timed_out:
        return False, "the reproduction test timed out"
    if tr.collection_error:
        return False, "the reproduction test has a collection error (import or syntax problem)"
    if tr.errored:
        return False, f"the reproduction test errored instead of failing: {_listed(tr.errored)}"
    if not tr.assertion_failures:
        return False, "the reproduction test did not fail with an assertion on the current code"
    return True, f"{len(tr.assertion_failures)} assertion failure(s): {_listed(tr.assertion_failures)}"


def suspicious_lines(diff: str) -> list[str]:
    """Added lines of a unified diff that match a SUSPICIOUS pattern (removed lines never count)."""
    found, in_hunk = [], False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            in_hunk = False          # file headers (---/+++/index/mode) follow until the first hunk
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith("+") and _SUSPICIOUS_RE.search(line[1:]):
            found.append(line[1:].strip())
    return found


def suspicious_test_lines(text: str, test_path: str) -> list[str]:
    """Lines of the reproduction test that match a TEST_SUSPICIOUS pattern, labelled with the file."""
    return [f"{test_path}: {line.strip()}" for line in text.splitlines() if _TEST_SUSPICIOUS_RE.search(line)]


def _ids_in(tr: TestRun, test_path: str) -> set[str]:
    return {t for t in tr.passed | tr.failed | tr.errored if t.split("::", 1)[0] == test_path}


def _policy_check(ws: Workspace, test_path: str, policy: Policy, since: str | None) -> ProofCheck:
    files = [f for f in ws.changed_files(since) if f != test_path]  # the frozen test is RepoFix's own file
    problems = [f"{f}: {reason}" for f in files if (reason := policy.refusal(f))]
    if len(files) > policy.max_files_changed:
        problems.append(f"{len(files)} files changed, limit {policy.max_files_changed}")
    if problems:
        return ProofCheck("policy", False, "; ".join(problems[:MAX_LISTED]))
    count = "1 file" if len(files) == 1 else f"{len(files)} files"
    return ProofCheck("policy", True, f"{count} changed, within the policy")


def proof_gate(executor: Executor, ws: Workspace, test_path: str, stable_passing: set[str],
               flaky: set[str] = frozenset(), log: Callable[[str], None] | None = None,
               policy: Policy | None = None, since: str | None = None) -> ProofReport:
    """Eight checks; the full suite runs FINAL_RUNS times so a fix must pass every time, not once.

    `since` (a review round's starting commit) limits the checks on what RepoFix wrote (tests and test config
    untouched, suspicious code, policy) to its new change, so a person's commits on the PR branch are not held
    against it. Every other check covers the whole change against the base."""
    policy = policy or Policy()
    checks = [ProofCheck("frozen_test_intact", ws.frozen_intact(),
                         "unchanged since reproduction" if ws.frozen_intact() else "the frozen test was modified")]

    edited = [f for f in ws.changed_files(since=since) if is_protected(f) and f != test_path]
    checks.append(ProofCheck("tests_unchanged", not edited,
                             "no test or test configuration changed" if not edited else f"changed: {', '.join(edited)}"))

    diff = ws.fix_diff()
    bad = suspicious_lines(ws.fix_diff(text=True, since=since))
    if (ws.root / test_path).is_file():
        bad += suspicious_test_lines(ws.read_file(test_path), test_path)
    checks.append(ProofCheck("suspicious_patch", not bad,
                             "no suspicious code added" if not bad else "added: " + "; ".join(bad[:5])))
    checks.append(_policy_check(ws, test_path, policy, since))

    if diff:
        with ws.without_fix():
            reverted = run_tests(executor, ws.root, [test_path])
    else:
        reverted = None
    runs = []
    for k in range(1, FINAL_RUNS + 1):
        runs.append(run_tests(executor, ws.root, policy.suite(test_path)))
        if log:
            r = runs[-1]
            log(f"run {k}: {len(r.passed)} passed, {len(r.failed)} failed, {len(r.errored)} errored"
                + (", collection error" if r.collection_error else "") + (", timed out" if r.timed_out else ""))
    broken_run = any(r.collection_error or r.timed_out for r in runs)

    # Tests of the frozen file: every one seen in any run, plus every one that fails without the fix
    # (so a test the fix makes skip is still required to pass).
    frozen = set().union(*(_ids_in(r, test_path) for r in runs))
    if reverted is not None:
        frozen |= _ids_in(reverted, test_path)
    missing = set().union(*(frozen - r.passed for r in runs))
    ok = bool(frozen) and not missing and not broken_run
    detail = (f"{len(frozen)} passed in all {FINAL_RUNS} runs" if ok
              else f"not passing in every run: {_listed(missing) or 'no test passed'}")
    checks.append(ProofCheck("fail_to_pass", ok, detail))

    broken = set().union(*(stable_passing - r.passed for r in runs))
    checks.append(ProofCheck("pass_to_pass", not broken and not broken_run,
                             f"{len(stable_passing)} tests pass in all {FINAL_RUNS} runs" if not broken
                             else f"broke: {_listed(broken)}"))

    passed_sets = [r.passed - set(flaky) for r in runs]
    changing = set().union(*passed_sets) - set.intersection(*passed_sets)
    checks.append(ProofCheck("consistent_results", not changing,
                             f"same results in all {FINAL_RUNS} runs" if not changing
                             else f"results changed between runs: {_listed(changing)}"))

    if reverted is None:
        checks.append(ProofCheck("revert_check", False, "there is no fix to revert"))
        return ProofReport(checks)
    ok = bool(reverted.assertion_failures) and not reverted.collection_error
    checks.append(ProofCheck("revert_check", ok,
                             "fails again without the fix" if ok else "the test does not fail without the fix"))
    return ProofReport(checks)
