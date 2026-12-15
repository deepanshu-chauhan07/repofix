"""Run RepoFix on one demo case (B01-B22, U01-U03) without GitHub: Docker sandbox, real store, fake GitHub.

    uv run python scripts/local_demo_run.py B01 --model fake
    uv run python scripts/local_demo_run.py B01 --model ollama-llama3.1-8b

The run shows up in `repofix runs` and the dashboard like any other run.
"""

from __future__ import annotations

import argparse
import tempfile
import time
from pathlib import Path

from repofix import cli
from repofix.demo import BUGS_DIR, build_demo, load_case
from repofix.executor import DockerExecutor, LocalExecutor, build_image
from repofix.github import FakeGitHub, allowed_owner
from repofix.llm.config import make_client
from repofix.models import Issue
from repofix.pipeline import Deps, run_issue
from repofix.store import Store


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("case", help="case id from demo/bugs, e.g. B06 or U02")
    p.add_argument("--model", default="fake")
    p.add_argument("--local", action="store_true", help="host execution, fake model only")
    a = p.parse_args()
    if a.local and a.model != "fake":
        raise SystemExit("--local is only allowed with --model fake")
    case = load_case(a.case)
    number = case.issue_number
    repo = f"{allowed_owner()}/repofix-demo"
    url = f"https://github.com/{repo}/issues/{number}"
    src = Path(tempfile.mkdtemp(prefix="repofix-demo-")) / "repo"
    build_demo(src, [case.id] if case.has_patch else [])
    github = FakeGitHub({(repo, number): Issue(repo, number, case.title, case.body, url)}, src)
    script = BUGS_DIR / case.id / "fake_script.json" if a.model == "fake" else None
    llm = make_client(a.model, script)
    def executor_factory(root):
        return LocalExecutor() if a.local else DockerExecutor(build_image(root))
    store = Store(cli.DATA_DIR / "repofix.db")
    started = time.monotonic()
    rid = run_issue(url, Deps(llm, github, executor_factory, store, cli.RUNS_DIR, open_pr=True))
    run = store.get_run(rid)
    print(f"run {rid}: {run['state']}  {run['reason'] or ''}")
    print(f"tokens: {run['prompt_tokens'] + run['completion_tokens']:,}  wall time: {time.monotonic() - started:.0f}s")
    if github.prs:
        print("draft PR (fake GitHub, nothing was pushed):")
        print(github.prs[0]["body"])


if __name__ == "__main__":
    main()
