import json
import tempfile
from pathlib import Path

from typer.testing import CliRunner

from repofix import cli
from repofix.demo import BUGS_DIR, build_demo
from repofix.github import FakeGitHub
from repofix.models import Issue

REPO = "deepanshu-chauhan07/repofix-demo"
URL = f"https://github.com/{REPO}/issues/1"


def test_fix_with_fake_model_no_pr(tmp_path, monkeypatch):
    build_demo(tmp_path / "src", ["B01"])
    fake = FakeGitHub({(REPO, 1): Issue(REPO, 1, "Discount applied twice", "body", URL)}, tmp_path / "src")
    monkeypatch.setattr(cli, "github_factory", lambda repo: fake)
    monkeypatch.setattr(cli, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(cli, "RUNS_DIR", tmp_path / "runs")
    script = BUGS_DIR / "B01/fake_script.json"
    result = CliRunner().invoke(cli.app, ["fix", URL, "--model", "fake", "--script", str(script), "--no-pr", "--local"])
    assert result.exit_code == 0, result.output
    assert "VERIFIED" in result.output
    runs = CliRunner().invoke(cli.app, ["runs"])
    assert "VERIFIED" in runs.output and "#1" in runs.output


def test_local_executor_refused_for_real_models(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "github_factory", lambda repo: None)
    result = CliRunner().invoke(cli.app, ["fix", URL, "--model", "groq-gpt-oss-120b", "--local"])
    assert result.exit_code != 0 and "--local" in result.output


def test_bad_url_is_rejected():
    result = CliRunner().invoke(cli.app, ["fix", "https://example.com/x"])
    assert result.exit_code != 0 and "not a GitHub issue URL" in result.output


class _Cfg:
    webhook_secret = "s"
    smee_url = "https://smee.io/abc"
    model = "fake"


def test_serve_webhooks_refuses_without_docker(monkeypatch):
    class OkAuth:
        def __init__(self, config):
            pass

        def check_app(self):
            pass
    monkeypatch.setattr(cli, "load_app_config", lambda: _Cfg())
    monkeypatch.setattr(cli, "AppAuth", OkAuth)
    monkeypatch.setattr(cli, "docker_running", lambda: False)
    result = CliRunner().invoke(cli.app, ["serve", "--webhooks"])
    assert result.exit_code != 0 and "Docker is not running" in result.output


def test_serve_webhooks_refuses_wrong_app_owner(monkeypatch):
    from repofix.app_auth import AppAuthError

    class WrongOwner:
        def __init__(self, config):
            pass

        def check_app(self):
            raise AppAuthError("the GitHub App belongs to 'someone-else', not 'deepanshu-chauhan07'")
    monkeypatch.setattr(cli, "load_app_config", lambda: _Cfg())
    monkeypatch.setattr(cli, "AppAuth", WrongOwner)
    monkeypatch.setattr(cli, "docker_running", lambda: True)
    result = CliRunner().invoke(cli.app, ["serve", "--webhooks"])
    assert result.exit_code != 0 and "someone-else" in result.output


def test_policy_command_valid_and_invalid(tmp_path):
    good = tmp_path / "good.yml"
    good.write_text("max_files_changed: 2\n")
    res = CliRunner().invoke(cli.app, ["policy", str(good)])
    assert res.exit_code == 0, res.output
    assert "max_files_changed: 2" in res.output
    bad = tmp_path / "bad.yml"
    bad.write_text("review_rounds: 9\n")
    res = CliRunner().invoke(cli.app, ["policy", str(bad)])
    assert res.exit_code == 1 and "review_rounds" in res.output


def test_policy_command_missing_file_shows_defaults(tmp_path):
    res = CliRunner().invoke(cli.app, ["policy", str(tmp_path / "none.yml")])
    assert res.exit_code == 0 and "the defaults apply" in res.output and "max_files_changed: 3" in res.output


def test_serve_model_override_and_unknown_model(monkeypatch):
    import uvicorn

    from repofix import worker as worker_mod
    from repofix.app_auth import AppConfig

    class OkAuth:
        def __init__(self, config):
            pass

        def check_app(self):
            pass
    seen = {}

    class StubWorker:
        def __init__(self, store, factory):
            pass

        def start(self):
            seen["started"] = True

    def fake_factory(config, auth, store, runs_dir):
        seen["model"] = config.model
        return lambda job, n: None
    monkeypatch.setattr(cli, "load_app_config", lambda: AppConfig(1, "x", "k", "s", "https://smee.io/a",
                                                                   model="ollama-llama3.1-8b"))
    monkeypatch.setattr(cli, "AppAuth", OkAuth)
    monkeypatch.setattr(cli, "docker_running", lambda: True)
    monkeypatch.setattr(cli, "DATA_DIR", Path(tempfile.mkdtemp()))
    monkeypatch.setattr(worker_mod, "Worker", StubWorker)
    monkeypatch.setattr(worker_mod, "app_deps_factory", fake_factory)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
    result = CliRunner().invoke(cli.app, ["serve", "--webhooks", "--model", "fake"])
    assert result.exit_code == 0, result.output
    assert seen == {"model": "fake", "started": True} and "model fake" in result.output
    result = CliRunner().invoke(cli.app, ["serve", "--webhooks", "--model", "nope"])
    assert result.exit_code == 1 and "unknown model" in result.output


def _bench_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(cli, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(cli, "RESULTS_DIR", tmp_path / "results")


def test_bench_command_runs_fake_case_and_report(tmp_path, monkeypatch):
    _bench_dirs(tmp_path, monkeypatch)
    res = CliRunner().invoke(cli.app, ["bench", "--model", "fake", "--cases", "B01", "--local"])
    assert res.exit_code == 0, res.output
    assert "B01: PR_OPEN resolved" in res.output and "resolved 1/1" in res.output
    data = json.loads((tmp_path / "results" / "fake.json").read_text())
    assert data["cases"][0]["resolved"] is True
    res = CliRunner().invoke(cli.app, ["bench-report"])
    assert res.exit_code == 0 and "| fake (scripted replay, not a measurement) | 1 | 1/1 (100.0%)" in (tmp_path / "results" / "RESULTS.md").read_text()


def test_bench_refuses_local_for_real_model_and_unknown_case(tmp_path, monkeypatch):
    _bench_dirs(tmp_path, monkeypatch)
    res = CliRunner().invoke(cli.app, ["bench", "--model", "ollama-llama3.1-8b", "--local"])
    assert res.exit_code == 1 and "--local" in res.output
    res = CliRunner().invoke(cli.app, ["bench", "--model", "fake", "--cases", "Z99", "--local"])
    assert res.exit_code == 1 and "unknown case" in res.output
