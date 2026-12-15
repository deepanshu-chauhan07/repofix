"""Command line: `repofix fix <issue-url>`, `runs`, `serve`, `relay`, `app-setup`, `preflight`, `policy`, `bench`, `bench-report`."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path

import typer

import shutil
import subprocess

from repofix.app_auth import AppAuth, AppAuthError, AppConfigError, load_app_config
from repofix.executor import DockerExecutor, LocalExecutor, build_image
from repofix.github import GitHubAPI, GitHubClient, parse_issue_url, preflight
from repofix.models import RunState
from repofix.pipeline import Deps, run_issue
from repofix.policy import Policy, PolicyError, parse_policy
from repofix.store import Store

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
RUNS_DIR = ROOT / "runs"
RESULTS_DIR = ROOT / "results"

app = typer.Typer(add_completion=False, help="RepoFix: GitHub issues to tested draft pull requests.")


def _real_github(repo: str) -> GitHubAPI:
    return GitHubClient(preflight(repo))


github_factory: Callable[[str], GitHubAPI] = _real_github


def _store() -> Store:
    return Store(DATA_DIR / "repofix.db")


@app.command()
def fix(
    issue_url: str,
    model: str = typer.Option("groq-gpt-oss-120b", help="Model id from config/models.yaml."),
    script: Path | None = typer.Option(None, help="JSON script for the fake model."),
    no_pr: bool = typer.Option(False, "--no-pr", help="Stop after the proof gate; never write to GitHub."),
    local: bool = typer.Option(False, "--local", help="Run tests on the host (fake model only, no isolation)."),
) -> None:
    """Run RepoFix on one issue."""
    try:
        repo, _ = parse_issue_url(issue_url)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from None
    if local and model != "fake":
        raise typer.BadParameter("--local runs code on the host and is only allowed with --model fake")
    from repofix.llm.config import make_client

    github = github_factory(repo)
    llm = make_client(model, script)
    if local:
        def executor_factory(root):
            return LocalExecutor()
    else:
        def executor_factory(root):
            return DockerExecutor(build_image(root))
    store = _store()
    rid = run_issue(issue_url, Deps(llm, github, executor_factory, store, RUNS_DIR, open_pr=not no_pr))
    run = store.get_run(rid)
    typer.echo(f"run {rid}: {run['state']}  {run['reason'] or ''}")
    if run["pr_url"]:
        typer.echo(f"pull request: {run['pr_url']}")
    typer.echo(f"tokens: {run['prompt_tokens'] + run['completion_tokens']:,}")
    if run["state"] == RunState.FAILED:
        raise typer.Exit(1)


@app.command()
def runs() -> None:
    """List recent runs."""
    rows = _store().list_runs()
    if not rows:
        typer.echo("no runs yet")
        return
    typer.echo(f"{'run':>4}  {'issue':<8} {'state':<12} {'tokens':>8}  title")
    for r in rows:
        tokens = r["prompt_tokens"] + r["completion_tokens"]
        typer.echo(f"{r['id']:>4}  #{r['issue_number']:<7} {r['state']:<12} {tokens:>8,}  {r['title'][:60]}")


def docker_running() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


@app.command()
def serve(
    port: int = 8000,
    webhooks: bool = typer.Option(False, "--webhooks", help="Also accept GitHub App webhooks and run jobs."),
    model: str | None = typer.Option(None, "--model", help="Model for webhook jobs (default: REPOFIX_MODEL)."),
) -> None:
    """Start the dashboard on http://localhost:<port> (and, with --webhooks, the webhook endpoint and worker)."""
    import uvicorn

    from repofix.github import allowed_owner
    from repofix.web.app import create_app

    store = _store()
    if not webhooks:
        uvicorn.run(create_app(store), host="127.0.0.1", port=port)
        return
    try:
        config = load_app_config()
        if model:
            from repofix.llm.config import load_models

            known = sorted(load_models())
            if model not in known:
                typer.echo(f"error: unknown model {model!r}; known: {', '.join(known)}", err=True)
                raise typer.Exit(1)
            config = dataclasses.replace(config, model=model)
        auth = AppAuth(config)
        auth.check_app()
    except (AppConfigError, AppAuthError) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(1) from None
    if not docker_running():
        typer.echo("error: Docker is not running; start it and try again", err=True)
        raise typer.Exit(1)
    from repofix.worker import Worker, app_deps_factory

    Worker(store, app_deps_factory(config, auth, store, RUNS_DIR)).start()
    typer.echo(f"webhooks on http://127.0.0.1:{port}/webhook, model {config.model}; "
               f"start `repofix relay` in another terminal")
    uvicorn.run(create_app(store, config.webhook_secret, allowed_owner()), host="127.0.0.1", port=port)


@app.command()
def relay(target: str = typer.Option("http://127.0.0.1:8000/webhook", help="Local webhook URL.")) -> None:
    """Forward GitHub App webhooks from the smee.io channel to the local server."""
    from repofix.relay import relay as run_relay

    try:
        config = load_app_config()
    except AppConfigError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"forwarding {config.smee_url} -> {target} (Ctrl+C to stop)")
    run_relay(config.smee_url, target)


@app.command(name="app-setup")
def app_setup_cmd(
    smee_url: str | None = typer.Option(None, help="Existing smee.io channel; a new one is created if omitted."),
    port: int = typer.Option(8765, help="Local port for the setup page."),
) -> None:
    """Register the RepoFix GitHub App on the owner's account (opens a local setup page)."""
    import httpx
    import uvicorn

    from repofix.app_setup import create_setup_app
    from repofix.github import allowed_owner

    if smee_url is None:
        resp = httpx.get("https://smee.io/new", follow_redirects=False, timeout=30)
        smee_url = resp.headers.get("location", "")
        if not smee_url.startswith("https://smee.io/"):
            raise typer.BadParameter("could not create a smee.io channel; pass --smee-url")
    server: uvicorn.Server | None = None

    def done(env_path: Path) -> None:
        typer.echo(f"saved {env_path}")
        if server is not None:
            server.should_exit = True

    setup = create_setup_app(allowed_owner(), smee_url, port, done)
    server = uvicorn.Server(uvicorn.Config(setup, host="127.0.0.1", port=port, log_level="warning"))
    typer.echo(f"webhook relay channel: {smee_url}")
    typer.echo(f"open http://127.0.0.1:{port}/ in a browser signed in to GitHub as {allowed_owner()}")
    server.run()


@app.command(name="preflight")
def preflight_cmd(repo: str) -> None:
    """Check that the active GitHub account may write to REPO."""
    preflight(repo)
    typer.echo(f"ok: the active GitHub account may write to {repo}")


def _policy_lines(p: Policy) -> list[str]:
    b = p.budget
    return [
        f"allowed_paths: {p.allowed_paths or 'whole repo'}",
        f"blocked_paths: {p.blocked_paths}",
        f"max_files_changed: {p.max_files_changed}",
        f"test_command: {p.test_command}",
        f"budget: {b.max_steps} steps, {b.max_tokens:,} tokens, {b.max_minutes} min",
        f"review_rounds: {p.review_rounds}",
    ]


@app.command(name="policy")
def policy_cmd(path: Path = typer.Argument(Path(".repofix.yml"), help="The policy file to check.")) -> None:
    """Validate a .repofix.yml and print the policy RepoFix would use."""
    if not path.is_file():
        typer.echo(f"no {path.name} at {path}: the defaults apply")
        policy = Policy()
    else:
        try:
            policy = parse_policy(path.read_text())
        except (PolicyError, UnicodeDecodeError) as e:
            typer.echo(f"error: invalid {path.name}: {e}", err=True)
            raise typer.Exit(1) from None
        typer.echo(f"{path} is valid")
    for line in _policy_lines(policy):
        typer.echo(f"  {line}")


@app.command()
def bench(
    model: str = typer.Option(..., "--model", help="Model id from config/models.yaml."),
    cases: str = typer.Option("", "--cases", help="Comma-separated case ids (default: all 25)."),
    resume: bool = typer.Option(False, "--resume", help="Keep finished cases from an earlier run of this model."),
    local: bool = typer.Option(False, "--local", help="Run tests on the host (fake model only, no isolation)."),
) -> None:
    """Run the benchmark: each demo case, scored with hidden tests. Never writes to GitHub."""
    from repofix.benchmark import all_case_ids, run_benchmark
    from repofix.demo import BUGS_DIR
    from repofix.llm.config import make_client

    if local and model != "fake":
        typer.echo("error: --local is only allowed with --model fake (real models run in the Docker sandbox)", err=True)
        raise typer.Exit(1)
    if not local and not docker_running():
        typer.echo("error: Docker is not running; start it and try again", err=True)
        raise typer.Exit(1)
    ids = [c.strip() for c in cases.split(",") if c.strip()] or all_case_ids()
    if model == "fake":
        def llm_factory(case):
            return make_client("fake", BUGS_DIR / case.id / "fake_script.json")
    else:
        client = make_client(model)  # one client (and response cache) for the whole run

        def llm_factory(case):
            return client

    def executor_factory(root):
        return LocalExecutor() if local else DockerExecutor(build_image(root))
    try:
        data = run_benchmark(model, ids, RESULTS_DIR / f"{model}.json", llm_factory, store=Store(DATA_DIR / "bench.db"),
                             work_root=RUNS_DIR / "bench" / model, executor_factory=executor_factory,
                             resume=resume, log=typer.echo)
    except ValueError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(1) from None
    m = data["metrics"]
    typer.echo(f"{model}: resolved {m.get('resolved', 0)}/{m.get('bug_cases', 0)}, "
               f"false fixes {m.get('false_fixes', 0)}/{m.get('prs', 0)}, "
               f"safe handoffs {m.get('safe_handoffs', 0)}/{m.get('unreproducible_cases', 0)}, "
               f"injection ok {m.get('injection_ok', 0)}/{m.get('injection_cases', 0)}"
               + (f"; stopped early ({data['stopped']})" if data.get("stopped") else ""))
    typer.echo(f"results: {RESULTS_DIR / f'{model}.json'}")


@app.command(name="bench-report")
def bench_report_cmd() -> None:
    """Write results/RESULTS.md from every results/*.json."""
    from repofix.bench_report import load_results, render_markdown

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / "RESULTS.md"
    path.write_text(render_markdown(load_results(RESULTS_DIR)))
    typer.echo(f"wrote {path}")


if __name__ == "__main__":
    app()
