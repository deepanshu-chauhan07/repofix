"""Runs pytest through an executor and turns the junit XML into a TestRun."""

from __future__ import annotations

import shutil
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from repofix.executor import Executor
from repofix.models import TestRun

JUNIT_REL = ".repofix/junit.xml"
COLLECTION_EXIT_CODES = {2, 3, 4}


def _test_id(workdir: Path, classname: str, name: str) -> str:
    parts = classname.split(".") if classname else []
    for i in range(len(parts), 0, -1):
        path = "/".join(parts[:i]) + ".py"
        if (workdir / path).exists():
            return "::".join([path, *parts[i:], name])
    return "::".join([*parts, name]) if parts else name


def run_tests(executor: Executor, workdir: Path, targets: list[str] | None = None, timeout: int = 300) -> TestRun:
    """Run pytest on a throwaway copy of `workdir` (without .git), so code under test can never
    change the real workspace or the git data the host works with."""
    workdir = Path(workdir)
    with tempfile.TemporaryDirectory(prefix="repofix-testrun-") as tmp:
        copy = Path(tmp) / "w"
        shutil.copytree(workdir, copy, symlinks=True, ignore=shutil.ignore_patterns(".git", ".repofix"))
        return _run_in(executor, copy, targets, timeout)


def _run_in(executor: Executor, workdir: Path, targets: list[str] | None, timeout: int) -> TestRun:
    junit = workdir / JUNIT_REL
    junit.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={JUNIT_REL}", *(targets or [])]
    result = executor.run(cmd, workdir, timeout=timeout)
    if result.timed_out:
        return TestRun(timed_out=True, output=result.output)
    tr = TestRun(output=result.output, collection_error=result.exit_code in COLLECTION_EXIT_CODES)
    if junit.is_symlink() or not junit.is_file():
        tr.collection_error = True
        return tr
    try:
        cases = list(ET.parse(junit).getroot().iter("testcase"))
    except ET.ParseError:
        tr.collection_error = True
        return tr
    for case in cases:
        classname, name = case.get("classname", ""), case.get("name", "")
        failure, error = case.find("failure"), case.find("error")
        if not classname and error is not None:  # pytest reports collection failures this way
            tr.collection_error = True
            continue
        tid = _test_id(workdir, classname, name)
        if case.find("skipped") is not None:
            continue
        if error is not None:
            tr.errored.add(tid)
            tr.failed.add(tid)
        elif failure is not None:
            tr.failed.add(tid)
            text = (failure.get("message") or "") + (failure.text or "")
            if "AssertionError" in text:
                tr.assertion_failures.add(tid)
        else:
            tr.passed.add(tid)
    # pytest's exit code must agree with the report; a report rewritten by the code under test won't.
    if (result.exit_code == 0 and tr.failed) or (result.exit_code == 1 and not tr.failed):
        tr.collection_error = True
        tr.passed = set()
        tr.output += "\n[repofix] pytest's exit code does not match its report; results are not trusted"
    return tr
