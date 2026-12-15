"""A compact map of the repo: Python files with their top-level classes and functions."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path


def _py_files(root: Path) -> list[str]:
    proc = subprocess.run(["git", "ls-files", "*.py"], cwd=root, capture_output=True, text=True)
    if proc.returncode == 0 and proc.stdout.strip():
        return sorted(proc.stdout.split())
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*.py") if ".git" not in p.parts)


def _symbols(path: Path) -> str:
    try:
        tree = ast.parse(path.read_text())
    except (SyntaxError, UnicodeDecodeError):
        return "(unparsable)"
    parts = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            parts.append(f"class {node.name}({', '.join(methods)})")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            parts.append(f"def {node.name}")
    return "; ".join(parts)


def build_repo_map(root: Path, max_chars: int = 6000) -> str:
    root = Path(root)
    lines = []
    for rel in _py_files(root):
        sym = _symbols(root / rel)
        lines.append(f"{rel}: {sym}" if sym else rel)
    out = "\n".join(lines)
    if len(out) > max_chars:
        out = out[:max_chars].rsplit("\n", 1)[0] + "\n[repo map truncated]"
    return out
