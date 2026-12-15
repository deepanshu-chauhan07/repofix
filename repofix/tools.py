"""The tools the agent can call. Every rule here is enforced in code, whatever the prompt says."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Literal

from repofix.executor import Executor
from repofix.policy import Policy
from repofix.testrun import run_tests
from repofix.workspace import Workspace

MAX_LINES = 400
MAX_CHARS = 20_000
MAX_HITS = 50
SEARCH_SUFFIXES = {".py", ".md", ".txt", ".toml", ".cfg", ".yaml", ".yml", ".ini"}
HIDDEN_DIRS = {".git", ".repofix", "__pycache__", ".pytest_cache", ".venv"}
TEST_OUTPUT_TAIL = 3000


class ToolError(Exception):
    """A refused or failed tool call. The message is sent back to the model."""


def _fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


_STR = {"type": "string"}
SCHEMAS = {
    "read_file": _fn("read_file", "Read a file with line numbers. Use start/end for long files.",
                     {"path": _STR, "start": {"type": "integer"}, "end": {"type": "integer"}}, ["path"]),
    "search": _fn("search", "Find a case-sensitive text in the repo's source and docs.", {"query": _STR}, ["query"]),
    "list_dir": _fn("list_dir", "List a directory of the repo.", {"path": _STR}, []),
    "write_test": _fn("write_test", "Write the reproduction test file (replaces its whole content).",
                      {"content": _STR}, ["content"]),
    "edit_file": _fn("edit_file", "Replace `old` with `new` in a source file. `old` must appear exactly once. "
                     "Use old='' to create a new file.", {"path": _STR, "old": _STR, "new": _STR},
                     ["path", "old", "new"]),
    "run_tests": _fn("run_tests", "Run pytest in the sandbox, optionally only some files or test ids.",
                     {"targets": {"type": "array", "items": _STR}}, []),
    "finish_reproduce": _fn("finish", "Call when the reproduction test is written and fails for the reported "
                            "reason.", {"summary": _STR}, ["summary"]),
    "finish_fix": _fn("finish", "Call when the fix is done and the tests pass.",
                      {"summary": _STR, "root_cause": _STR}, ["summary", "root_cause"]),
    "finish_review": _fn("finish", "Call when the review is addressed and the tests pass.", {"summary": _STR},
                         ["summary"]),
    "ask_human": _fn("ask_human", "Hand the review to a person when it asks for something these tools cannot do.",
                     {"reason": _STR}, ["reason"]),
}
PHASE_TOOLS = {
    "reproduce": ["read_file", "search", "list_dir", "write_test", "run_tests", "finish"],
    "fix": ["read_file", "search", "list_dir", "edit_file", "run_tests", "finish"],
    "review": ["read_file", "search", "list_dir", "edit_file", "run_tests", "ask_human", "finish"],
}
Phase = Literal["reproduce", "fix", "review"]


# Files that change how tests are collected or run. Editing them could fake a passing result.
# Every config file name pytest 9 reads, plus .gitattributes (it can turn diffs binary and hide changes).
TEST_CONFIG_NAMES = {"pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "pyproject.toml", "setup.cfg",
                     "tox.ini", "conftest.py", "sitecustomize.py", "usercustomize.py", ".gitattributes"}
# Package metadata can register pytest plugins (entry point group pytest11) that pytest loads automatically.
METADATA_SUFFIXES = (".dist-info", ".egg-info")
SHADOW_MODULES = {"pytest", "_pytest", "pluggy", "py"}


def _is_test_file(rel: str) -> bool:
    p = PurePosixPath(rel)
    if not p.parts:
        return False
    return (
        p.parts[0] == "tests"
        or p.name == "conftest.py"
        or (p.suffix == ".py" and (p.name.startswith("test_") or p.stem.endswith("_test")))
    )


def is_protected(rel: str) -> bool:
    """Tests and anything that controls how pytest runs: the fix phase may not change these."""
    p = PurePosixPath(rel)
    if not p.parts:
        return False
    first = PurePosixPath(p.parts[0])
    return (
        _is_test_file(rel)
        or p.name in TEST_CONFIG_NAMES
        or p.suffix in (".pth", ".egg-link")
        or any(part.endswith(METADATA_SUFFIXES) for part in p.parts)
        or first.stem in SHADOW_MODULES
    )


class ToolBox:
    def __init__(self, ws: Workspace, executor: Executor, phase: Phase, test_path: str,
                 policy: Policy | None = None):
        self.ws = ws
        self.executor = executor
        self.phase = phase
        self.test_path = test_path
        self.policy = policy or Policy()
        self.finished: dict | None = None

    def schemas(self) -> list[dict]:
        out = []
        for name in PHASE_TOOLS[self.phase]:
            out.append(SCHEMAS[f"finish_{self.phase}"] if name == "finish" else SCHEMAS[name])
        return out

    def call(self, name: str, args: dict) -> str:
        if name not in PHASE_TOOLS[self.phase]:
            raise ToolError(f"unknown tool {name!r} in the {self.phase} phase")
        try:
            return getattr(self, f"_t_{name}")(**args)
        except ToolError:
            raise
        except (TypeError, ValueError, IndexError) as e:
            raise ToolError(f"bad arguments for {name}: {e}") from e
        except UnicodeError:
            raise ToolError(f"{name}: the file is not UTF-8 text") from None
        except OSError as e:
            raise ToolError(f"{name}: {e.strerror or type(e).__name__}") from None

    # -- path guard ---------------------------------------------------------
    def _rel(self, path: str) -> str:
        if not isinstance(path, str) or not path.strip():
            raise ToolError("path must be a non-empty string")
        if path.startswith("/") or path.startswith("\\"):
            raise ToolError("paths are relative to the repo root")
        root = self.ws.root.resolve()
        full = (root / path).resolve()
        try:
            rel = full.relative_to(root)
        except ValueError:
            raise ToolError("path is outside the repo") from None
        hidden = [part for part in rel.parts if part in HIDDEN_DIRS]
        if hidden:
            raise ToolError(f"{hidden[0]} is not accessible")
        return rel.as_posix() if rel.parts else "."

    # -- tools --------------------------------------------------------------
    def _t_read_file(self, path: str, start: int = 1, end: int | None = None) -> str:
        rel = self._rel(path)
        p = self.ws.root / rel
        if not p.is_file():
            raise ToolError(f"no such file: {rel}")
        try:
            lines = p.read_bytes().decode("utf-8").splitlines()
        except UnicodeDecodeError:
            return "binary file"
        start = max(1, int(start))
        stop = len(lines) if end is None else min(len(lines), int(end))
        stop = min(stop, start + MAX_LINES - 1)
        body = "\n".join(f"{i}: {lines[i - 1]}" for i in range(start, stop + 1))
        truncated = stop < (len(lines) if end is None else min(len(lines), int(end)))
        if len(body) > MAX_CHARS:
            body, truncated = body[:MAX_CHARS], True
        if truncated:
            body += f"\n[truncated: file has {len(lines)} lines; read more with start/end]"
        return body

    def _walk(self, base: Path):
        root = self.ws.root.resolve()
        for p in sorted(base.rglob("*")):
            rel = p.relative_to(self.ws.root)
            if any(part in HIDDEN_DIRS for part in rel.parts) or p.is_symlink():
                continue
            if not p.resolve().is_relative_to(root):
                continue
            yield p, rel.as_posix()

    def _t_search(self, query: str) -> str:
        if not query:
            raise ToolError("query must not be empty")
        hits = []
        for p, rel in self._walk(self.ws.root):
            if not p.is_file() or p.suffix not in SEARCH_SUFFIXES:
                continue
            try:
                text = p.read_text()
            except UnicodeDecodeError:
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if query in line:
                    hits.append(f"{rel}:{n}: {line.strip()[:200]}")
                    if len(hits) >= MAX_HITS:
                        return "\n".join(hits) + f"\n[stopped at {MAX_HITS} matches]"
        return "\n".join(hits) or "no matches"

    def _t_list_dir(self, path: str = ".") -> str:
        rel = self._rel(path)
        base = self.ws.root / rel
        if not base.is_dir():
            raise ToolError(f"no such directory: {rel}")
        entries = []
        for p in sorted(base.iterdir()):
            if p.name in HIDDEN_DIRS:
                continue
            entries.append(p.name + ("/" if p.is_dir() else ""))
        return "\n".join(entries) or "(empty)"

    def _t_write_test(self, content: str) -> str:
        if self._rel(self.test_path) != self.test_path or (self.ws.root / self.test_path).is_symlink():
            raise ToolError(f"{self.test_path} cannot be written (it points outside the repo)")
        self.ws.write_file(self.test_path, str(content))
        return f"wrote {self.test_path} ({len(content.splitlines())} lines)"

    def _t_edit_file(self, path: str, old: str, new: str) -> str:
        rel = self._rel(path)
        if is_protected(rel) or rel == self.test_path:
            raise ToolError(f"{rel} is a test or test configuration file and cannot be changed while fixing; "
                            "change the source code instead")
        reason = self.policy.refusal(rel)
        if reason:
            raise ToolError(f"{rel} is not allowed by the repo's policy: {reason}")
        p = self.ws.root / rel
        if p.is_dir() or rel == ".":
            raise ToolError(f"{rel} is a directory")
        if not p.exists():
            if old:
                raise ToolError(f"no such file: {rel} (use old='' to create it)")
            self.ws.write_file(rel, new)
            return f"created {rel}"
        text = p.read_text()
        count = text.count(old) if old else 0
        if count != 1:
            raise ToolError(f"`old` must appear exactly once in {rel}; found {count} times")
        p.write_text(text.replace(old, new, 1))
        return f"edited {rel}"

    def _t_run_tests(self, targets: list[str] | None = None) -> str:
        if targets is not None and not isinstance(targets, list):
            raise ToolError("targets must be a list of test files or test ids")
        safe = []
        for t in targets or []:
            path, _, rest = str(t).partition("::")
            safe.append(self._rel(path) + (f"::{rest}" if rest else ""))
        written = (self.ws.root / self.test_path).is_file()
        tr = run_tests(self.executor, self.ws.root, safe or self.policy.suite(self.test_path if written else None))
        lines = [f"passed: {len(tr.passed)}, failed: {len(tr.failed)}"]
        if tr.timed_out:
            lines.append("timed out")
        if tr.collection_error:
            lines.append("collection error (a test file could not be imported)")
        lines += [f"FAILED {tid}" for tid in sorted(tr.failed)]
        lines.append("--- output (tail) ---")
        lines.append(tr.output[-TEST_OUTPUT_TAIL:])
        return "\n".join(lines)

    def _t_finish(self, summary: str, root_cause: str | None = None) -> str:
        if self.phase == "fix":
            if root_cause is None:
                raise ToolError("finish needs summary and root_cause")
            self.finished = {"summary": summary, "root_cause": root_cause}
        else:
            self.finished = {"summary": summary}
        return "finished"

    def _t_ask_human(self, reason: str) -> str:
        self.finished = {"ask_human": str(reason)}
        return "handed to a person"
