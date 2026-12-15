# Install guide

> Written for Larkfield Outdoor's platform engineer (fictional client). The steps are the real steps for this repository.

Time: about 45 minutes. Result: RepoFix running on one machine, installed on one repo, with a first draft PR from a test issue.

## 1. Machine

- Linux or macOS, 4 CPUs, 8 GB RAM, 20 GB disk.
- Python 3.11+, [uv](https://docs.astral.sh/uv/), git and Docker (running).
- For a local model: [Ollama](https://ollama.com) with `ollama pull llama3.1:8b`. For a hosted model: a Groq API key (free tier).

```bash
git clone <repofix repo> repofix && cd repofix
uv sync
uv run pytest -m "not docker and not network" -q     # should end with "passed"
```

## 2. Configuration

```bash
cp .env.example .env
```

| Variable | Where | Meaning |
|---|---|---|
| `REPOFIX_GITHUB_OWNER` | `.env` | The only GitHub account or org RepoFix may act on |
| `GROQ_API_KEY` | `.env` | Only for Groq models |
| `REPOFIX_MODEL` | `~/.config/repofix/app.env` | Model for webhook runs, e.g. `ollama-llama3.1-8b` or `groq-gpt-oss-120b` |

Secrets stay outside the repo. Never commit `.env` or anything in `~/.config/repofix/`.

## 3. The policy file

Add `.repofix.yml` to the target repo's default branch, agreed with the engineering lead:

```yaml
allowed_paths: ["src/larkfield/"]
blocked_paths: [".github/", "migrations/"]
max_files_changed: 3
test_command: "pytest -q tests"
budget: {max_steps: 25, max_tokens: 150000, max_minutes: 15}
review_rounds: 2
```

Check it before committing:

```bash
uv run repofix policy path/to/.repofix.yml
```

## 4. The GitHub App

```bash
uv run repofix app-setup
```

Open the printed local page while signed in to GitHub as the owner account. GitHub creates a private App with issues, pull requests and contents (write) and metadata (read) permissions. The credentials are saved to `~/.config/repofix/` with mode 600.

Install the App on the target repo only ("Only select repositories").

Webhook delivery:
- **Trial:** `app-setup` registers a smee.io channel. smee.io is public: anyone with the channel URL can read the payloads. Use it only for a test repo.
- **Production:** put a reverse proxy (for example Caddy or nginx with TLS) in front of `127.0.0.1:8000`, expose only `/webhook`, and set that URL as the App's webhook URL in the App settings. The dashboard stays on localhost.

## 5. Start

```bash
uv run repofix serve --webhooks          # dashboard on http://localhost:8000, webhook endpoint, worker
uv run repofix relay                     # trial only: forwards smee.io to the local server
```

Run both as services (systemd or similar) so they restart after a reboot. A run cut off by a restart is marked failed, not left half-done; queued jobs run after the restart.

## 6. Acceptance test

1. Open a small, reproducible bug issue on the target repo.
2. Add the `repofix` label.
3. On the dashboard, the run moves through `RECEIVED → TRIAGED → SANDBOX_READY → REPRODUCED → PATCHED → VERIFIED → PR_OPEN`.
4. A draft PR from `repofix-…[bot]` appears, with the proof table.
5. Click **Request changes** with a small request. A review round runs and pushes one more commit.

If the run ends `NEEDS_HUMAN`, read its reason on the run page. That is the expected behaviour for an issue it cannot prove, not an install failure.

## Uninstall

Uninstall the App from the repo (GitHub settings), stop the services, delete `~/.config/repofix/`, `data/` and `runs/`.
