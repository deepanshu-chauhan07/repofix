# RepoFix Plan 3 (M3: GitHub App + webhooks + dashboard) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Labeling an issue `repofix` on the owner's repo starts a run through a GitHub App webhook. The run opens its draft PR as `repofix[bot]`, and the dashboard shows runs, jobs and live progress.

**Architecture:**
- A GitHub App registered under the owner's account, through the manifest flow, signs requests with a JWT and gets a short-lived installation token for each job.
- Webhooks reach the laptop through a smee.io channel, and `repofix relay` forwards them to the local server.
- The server checks the HMAC signature, skips repeated deliveries, routes the event to a job in SQLite and returns `202`. A single worker thread runs the jobs one at a time through the existing pipeline.
- The dashboard gains live updates (server-sent events), a jobs page, a sandbox log and a benchmark page that waits for M5.

**Tech Stack:** as Plans 1–2, plus `pyjwt[crypto]` for App JWTs (RS256). No new frontend dependencies: Jinja2, plain CSS and a little vanilla JS.

**Spec:** `docs/superpowers/specs/2026-12-15-repofix-design.md` (sections 3, 5.1, 5.8, 5.10, 6, 10, 11, 12/M3). Plans 1 and 2 are in `docs/superpowers/plans/`.

## Global Constraints

- Everything from Plans 1–2 still applies: English only, $0, sandbox flags, no AI styling, original demo content, tokens never in logs, errors, the DB, the UI or URLs.
- No real LLM calls in tests. All tests use the fake model, and HTTP is mocked with `httpx.MockTransport`.
- **GitHub writes:** only through the App registered under `deepanshu-chauhan07`, or the existing `gh`-preflight path. Every installation token request checks that the installation's account is `allowed_owner()`.
- **Secrets and config:** App credentials live outside the repo, in `~/.config/repofix/app.env` and `~/.config/repofix/app-key.pem`, both with mode `0600`. Nothing secret goes into the repo or `data/`.
- **Owner approval:** the App is registered, installed and given labels by the owner in their browser. Any step that writes to GitHub (installing, labeling an issue, the real end-to-end run) asks the owner first.
- **Self-triggering:** events sent by the App itself, by any bot, or from repos not owned by `allowed_owner()` never start a run.
- **Out of scope here:** the Policy page and `.repofix.yml` come in M4; Langfuse tracing stays optional and is not added.
- **Run states:** this plan adds `IN_REVIEW` and `MERGED`. The review loop itself is M4: in M3, a "changes requested" review only records `IN_REVIEW`.

## Review Focus

1. GitHub redelivers a webhook (same `X-GitHub-Delivery`) → exactly one job. → Task 3 `test_duplicate_delivery_enqueues_once`.
2. A label event arrives while a run for that issue is still active (for example, an issue created with the label sends more than one event) → exactly one run. → Task 4 `test_second_fix_job_for_active_issue_is_skipped`.
3. An event sent by `repofix[bot]` or any bot, or from a repo of another owner → ignored, no job. → Task 3 `test_bot_and_foreign_events_are_ignored`.
4. The server stops while a job is running → on the next start, the job and its run are marked failed with "server restarted", never left running forever. → Task 4 `test_restart_marks_interrupted_jobs_failed`.
5. Webhook bytes come back from the smee relay re-encoded, with non-ASCII text (`₹`) and `/` in the body → the HMAC still verifies. → Task 5 `test_relay_body_matches_github_bytes`.

---

## File Structure

```
repofix/app_auth.py        AppConfig, load_app_config(), app_jwt(), AppAuth (installation tokens, bot identity, owner checks)
repofix/app_setup.py       manifest flow: build_manifest(), save_app_credentials(), setup server
repofix/webhooks.py        verify_signature(), route_event() -> Job | None
repofix/worker.py          Worker: run_once(), start(), recover(); deps per job
repofix/relay.py           smee SSE client: parse_sse(), github_body(), relay()
repofix/store.py           + deliveries, jobs tables, sandbox log column, run lookups
repofix/models.py          + RunState.IN_REVIEW, RunState.MERGED; Job dataclass
repofix/workspace.py       commit_branch(..., author=None)
repofix/pipeline.py        Deps.commit_author, sandbox log lines
repofix/web/app.py         + POST /webhook, SSE streams, /jobs, /benchmark, partials
repofix/web/templates/     + jobs.html, benchmark.html, _run_live.html; nav in base.html
repofix/cli.py             + app-setup, relay, serve --webhooks
docs/milestones/M3.md      real runs only
```

---

### Task 1: GitHub App auth

**Files:**
- Create: `repofix/app_auth.py`
- Modify: `pyproject.toml` (add `pyjwt[crypto]`)
- Test: `tests/test_app_auth.py`

**Interfaces:**
- Consumes: `allowed_owner()` from `repofix/github.py`.
- Produces:
  - `APP_DIR = Path.home() / ".config" / "repofix"`
  - `@dataclass AppConfig(app_id: int, slug: str, private_key: str, webhook_secret: str, smee_url: str, model: str)`
  - `load_app_config(env_file: Path = APP_DIR / "app.env") -> AppConfig`. It reads `REPOFIX_APP_ID`, `REPOFIX_APP_SLUG`, `REPOFIX_APP_KEY_FILE`, `REPOFIX_WEBHOOK_SECRET`, `REPOFIX_SMEE_URL` and `REPOFIX_MODEL`, which defaults to `ollama-llama3.1-8b`. A missing file or key raises `AppConfigError`, whose message names the missing key and never contains a value.
  - `app_jwt(app_id: int, private_key: str, now: int) -> str`: RS256 with claims `iat = now - 60`, `exp = now + 540`, `iss = str(app_id)`.
  - `class AppAuth(config: AppConfig, transport: httpx.BaseTransport | None = None, clock=time.time)` with:
    - `check_app() -> None`: `GET /app` with the JWT; `owner.login` must equal `allowed_owner()`.
    - `installation_token(repo: str) -> str`: `GET /repos/{repo}/installation`, then `POST /app/installations/{id}/access_tokens`. It refuses unless `account.login == allowed_owner()` and the repo owner is `allowed_owner()`.
    - `bot_identity() -> tuple[str, str]`: `GET /users/{slug}[bot]` gives `("{slug}[bot]", "{id}+{slug}[bot]@users.noreply.github.com")`.
  - `AppAuthError(RuntimeError)`. Its messages never contain the JWT, the token or the key.

- [ ] **Step 1: Write failing tests.** Generate a 2048-bit RSA key in a fixture with `cryptography`, and mock HTTP with `httpx.MockTransport`.
  - `test_jwt_claims_and_signature`: decoding with the public key gives `iss == "123"`, `exp - iat == 600`, `iat == now - 60`.
  - `test_installation_token_for_owner_repo`: returns `"ghs_test"`, and the POST carried `Authorization: Bearer <jwt>`.
  - `test_installation_on_other_account_refused`: the installation account is `someone-else`, so `AppAuthError` is raised and no `access_tokens` request is made.
  - `test_repo_of_other_owner_refused`: `installation_token("other/repo")` raises before any HTTP call.
  - `test_check_app_wrong_owner_refused`.
  - `test_bot_identity`: user id `42` and slug `repofix-deepanshu` give `("repofix-deepanshu[bot]", "42+repofix-deepanshu[bot]@users.noreply.github.com")`.
  - `test_errors_never_contain_secrets`: a 500 response's `AppAuthError` text contains neither the JWT nor `ghs_`.
  - `test_load_app_config_missing_key_names_key`: a file without `REPOFIX_WEBHOOK_SECRET` raises, and the message contains `REPOFIX_WEBHOOK_SECRET`.
- [ ] **Step 2: Run** `uv run pytest tests/test_app_auth.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement.** Run `uv add 'pyjwt[crypto]'`.
- [ ] **Step 4: Run** `uv run pytest tests/test_app_auth.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "GitHub App auth: JWT, installation tokens, owner checks"`

---

### Task 2: App registration (manifest flow)

**Files:**
- Create: `repofix/app_setup.py`
- Modify: `repofix/cli.py` (command `app-setup`)
- Test: `tests/test_app_setup.py`

**Interfaces:**
- Consumes: `APP_DIR` and `AppConfig` from Task 1; `allowed_owner()`.
- Produces:
  - `build_manifest(owner: str, smee_url: str, redirect_url: str) -> dict`, with these keys:
    - `name`: `f"RepoFix {owner}"`
    - `url`: `f"https://github.com/{owner}"`
    - `hook_attributes`: `{"url": smee_url, "active": true}`
    - `redirect_url`
    - `public`: `false`
    - `default_permissions`: `{"issues": "write", "pull_requests": "write", "contents": "write", "metadata": "read"}`
    - `default_events`: `["issues", "pull_request", "pull_request_review"]`
  - `save_app_credentials(conversion: dict, smee_url: str, app_dir: Path = APP_DIR, model: str = "ollama-llama3.1-8b") -> Path`. It writes `app.env` and `app-key.pem`, both mode `0600`. It refuses, writing nothing, if `conversion["owner"]["login"] != allowed_owner()`. It returns the `app.env` path.
  - `create_setup_app(owner, smee_url, port, on_done) -> FastAPI`:
    - `GET /` serves a form that auto-submits the manifest to `https://github.com/settings/apps/new?state=<random>`.
    - `GET /callback?code=&state=` checks `state`, posts to `https://api.github.com/app-manifests/{code}/conversions`, calls `save_app_credentials`, and shows the next step (install the App on `repofix-demo` only).
  - CLI `repofix app-setup [--smee-url URL] [--port 8765]`. When `--smee-url` is missing, it creates a channel by following the redirect of `https://smee.io/new`. It prints the local URL to open in a browser.
- [ ] **Step 1: Write failing tests:**
  - `test_manifest_permissions_and_events`: the exact permissions and events above, and `public is False`.
  - `test_save_credentials_files_and_modes`: both files exist with mode `0o600`; `app.env` holds `REPOFIX_APP_ID=7` and `REPOFIX_APP_SLUG=repofix-x`, and the pem holds the key.
  - `test_save_refuses_other_owner`: raises, and `app_dir` stays empty.
  - `test_callback_rejects_wrong_state`: returns 400, and the conversion endpoint is never called.
  - `test_setup_page_contains_manifest`: `GET /` has a form posting to `github.com/settings/apps/new` with the manifest JSON.
- [ ] **Step 2: Run** `uv run pytest tests/test_app_setup.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Mock the conversion HTTP with a transport injected into `create_setup_app`.
- [ ] **Step 4: Run** the same tests. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "App registration through the manifest flow"`

---

### Task 3: Webhook intake

**Files:**
- Create: `repofix/webhooks.py`
- Modify: `repofix/models.py`, `repofix/store.py`, `repofix/web/app.py`
- Test: `tests/test_webhooks.py`

**Interfaces:**
- Produces:
  - `RunState.IN_REVIEW`, `RunState.MERGED` (`MERGED` joins `FINAL_STATES`).
  - `@dataclass Job(kind: Literal["fix", "review", "merged"], repo: str, number: int, delivery_id: str, detail: str = "")`. `number` is the issue number for `fix` and the PR number otherwise.
  - `verify_signature(secret: str, body: bytes, header: str | None) -> bool`: `sha256=` HMAC compared with `hmac.compare_digest`. A missing or malformed header gives `False`.
  - `route_event(event: str, payload: dict, delivery_id: str, owner: str) -> Job | None`:
    - `issues` with action `labeled` and `label.name == "repofix"` gives `fix`.
    - `pull_request_review` with action `submitted` gives `review`, with `detail` set to the review state.
    - `pull_request` with action `closed` and `merged == true` gives `merged`.
    - Everything else gives `None`, and so does any event where `sender.type == "Bot"`, the sender login ends in `[bot]`, or `repository.owner.login != owner`.
  - Store tables:
    - `deliveries(id TEXT PRIMARY KEY, event TEXT, received_at TEXT, outcome TEXT)`
    - `jobs(id INTEGER PK, kind, repo, number, delivery_id, state TEXT /* queued|running|done|failed|skipped */, run_id INTEGER, detail TEXT, created_at, finished_at)`
  - Store methods:
    - `record_delivery(delivery_id: str, event: str) -> bool` (False when already seen)
    - `set_delivery_outcome(delivery_id, outcome)`
    - `enqueue(job: Job) -> int`
    - `claim_next_job() -> dict | None` (atomic `queued` → `running`)
    - `finish_job(job_id, state, detail="", run_id=None)`
    - `jobs(limit=100) -> list[dict]`
    - `deliveries(limit=100) -> list[dict]`
    - `active_run(repo, number) -> int | None` (newest run for the issue not in `FINAL_STATES`)
    - `run_for_pr(repo, pr_number) -> int | None` (matches `pr_url` ending `/pull/{n}`)
  - `create_app(store, webhook_secret: str | None = None, owner: str | None = None)`. `POST /webhook` exists only when `webhook_secret` is set, and responds:
    - `401` for a bad signature, with nothing recorded;
    - `200 {"status": "duplicate"}` for a delivery already seen;
    - `202 {"status": "queued", "job": id}` for a routed event;
    - `202 {"status": "ignored"}` for anything else.
  - The handler only reads, records and enqueues. It never runs the pipeline.
- [ ] **Step 1: Write failing tests** using FastAPI `TestClient`, real HMACs computed in the test, and a tmp-path store:
  - `test_signature_valid_and_invalid`: unit tests of `verify_signature`, including header `None` and `sha1=...`.
  - `test_webhook_rejects_bad_signature`: returns 401, and `store.deliveries()` is empty.
  - `test_label_event_enqueues_fix_job`: returns 202, and the job has `kind == "fix"`, `number == 1`, `state == "queued"`.
  - `test_duplicate_delivery_enqueues_once`: the same delivery id twice gives `202` and then `200 duplicate`, with one job.
  - `test_bot_and_foreign_events_are_ignored`, parametrized over a sender of type `Bot`, a sender login `repofix-deepanshu[bot]` and repo owner `someone-else`: each returns 202 ignored, with no job.
  - `test_other_label_ignored`: label `bug` gives no job.
  - `test_review_and_merge_events_route`.
  - `test_no_webhook_route_without_secret`: `POST /webhook` returns 404 or 405.
- [ ] **Step 2: Run** `uv run pytest tests/test_webhooks.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Read the raw body with `await request.body()` before parsing JSON.
- [ ] **Step 4: Run** `uv run pytest tests/test_webhooks.py tests/test_store.py tests/test_web.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Webhook intake: signature check, dedupe, routing, job queue"`

---

### Task 4: Worker, runs over the App, sandbox log

**Files:**
- Create: `repofix/worker.py`
- Modify: `repofix/pipeline.py`, `repofix/workspace.py`, `repofix/store.py`
- Test: `tests/test_worker.py`, plus additions to `tests/test_pipeline.py` and `tests/test_workspace.py`

**Interfaces:**
- Consumes: the Task 3 store methods and `Job`; `AppAuth` from Task 1; `run_issue` and `Deps`.
- Produces:
  - `Workspace.commit_branch(branch, message, author: tuple[str, str] | None = None) -> str`. It passes `-c user.name=... -c user.email=...` for that one commit.
  - `Deps.commit_author: tuple[str, str] | None = None`. The pipeline passes it to `commit_branch`.
  - The store gains a `log TEXT` column on runs, `append_log(run_id, line)` (a timestamped line) and `UPDATABLE` stays unchanged. The pipeline logs:
    - the sandbox image tag;
    - the baseline counts (`N stable, M flaky`);
    - one line per proof final run (`run k: P passed, F failed`).
  - `DepsFactory = Callable[[Job], Deps]`.
  - `class Worker(store: Store, deps_factory: DepsFactory, poll_seconds: float = 1.0)` with:
    - `recover() -> int`: jobs left `running` become `failed` with detail `"server restarted"`, and their runs, if not final, become `FAILED` with reason `"server restarted"`. It returns the count.
    - `run_once() -> bool`: claims one job and runs it. It returns False when idle. Its behaviour per job kind:
      - `fix`: if `store.active_run(repo, number)` exists, the job is `skipped` with detail `"run <id> already active"`. Otherwise `run_issue(f"https://github.com/{repo}/issues/{number}", deps_factory(job))` runs and the job finishes `done` with its `run_id`.
      - `review`: the PR's run moves to `IN_REVIEW` with detail `"review: <state>; review loop arrives in M4"`.
      - `merged`: the PR's run moves to `MERGED`.
      - Any exception: the job ends `failed`. Its detail is the exception text with every match of `gh[pousr]_[A-Za-z0-9_]+` and `Bearer \S+` replaced by `***` (`redact()` in `worker.py`).
    - `start() -> threading.Thread`: a daemon loop that calls `recover()` once, then `run_once()`, and sleeps `poll_seconds` when idle.
  - `app_deps_factory(config: AppConfig, auth: AppAuth, store: Store, runs_dir: Path) -> DepsFactory`. For each job it:
    - gets a fresh installation token;
    - builds `GitHubClient(token)` and `DockerExecutor(build_image(root))`;
    - sets the model from `config.model`;
    - sets `commit_author=auth.bot_identity()`.
    - If `config.model == "fake"` and the repo is `f"{allowed_owner()}/repofix-demo"`, the script is `demo/bugs/<case>/fake_script.json` for the case with that issue number. If no script exists, the job fails with `"no fake script for issue N"`.
- [ ] **Step 1: Write failing tests.** Use the fake model, `LocalExecutor`, `FakeGitHub` and a deps factory written in the test:
  - `test_worker_runs_fix_job_to_pr_open`: B01 through the worker gives job `done`, run `PR_OPEN`, and `job.run_id` set.
  - `test_second_fix_job_for_active_issue_is_skipped`: with an active (non-final) run in the store for issue 1, the job becomes `skipped` and no new run is created.
  - `test_restart_marks_interrupted_jobs_failed`: a job left `running` and a run left `PATCHED` both become failed with "server restarted" after `recover()`.
  - `test_review_and_merged_jobs_update_run_state`: `PR_OPEN` → `IN_REVIEW` → `MERGED`, with events recorded.
  - `test_job_error_marks_failed_without_secret`: when the deps factory raises an error containing `ghs_secret`, the job is `failed` and its detail does not contain `ghs_secret`.
  - In `tests/test_workspace.py`, `test_commit_author_override`: `git log -1 --format=%an <%ae>` equals the given identity.
  - In `tests/test_pipeline.py`, `test_sandbox_log_lines`: the B01 run log contains `stable` and `run 3:`.
- [ ] **Step 2: Run** `uv run pytest tests/test_worker.py tests/test_workspace.py tests/test_pipeline.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Job worker: runs over the GitHub App, bot commits, restart recovery, sandbox log"`

---

### Task 5: smee relay and the server commands

**Files:**
- Create: `repofix/relay.py`
- Modify: `repofix/cli.py`
- Test: `tests/test_relay.py`, `tests/test_cli.py`

**Interfaces:**
- Produces:
  - `parse_sse(lines: Iterable[str]) -> Iterator[tuple[str, str]]`: `(event, data)` pairs. Multi-line `data:` fields are joined with `\n`, and comment lines starting with `:` are skipped.
  - `github_body(body: object) -> bytes`: `json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()`. GitHub sends compact UTF-8 JSON, so this rebuilds the bytes GitHub signed.
  - `relay(smee_url: str, target: str, client: httpx.Client | None = None, stop: Callable[[], bool] = lambda: False) -> int`. It forwards each smee event with data JSON to `target`:
    - the body is `github_body(data["body"])`;
    - the headers are `x-github-event`, `x-github-delivery`, `x-hub-signature-256` and `content-type: application/json`, taken from the data's lowercase keys.
    - It returns the count forwarded and reconnects with backoff when the stream drops.
  - The CLI gains:
    - `repofix relay [--target http://127.0.0.1:8000/webhook]`, with the smee URL read from `load_app_config()`.
    - `repofix serve --webhooks`, which:
      - loads the App config;
      - runs `AppAuth.check_app()` and refuses to start on the wrong owner;
      - checks that Docker is running (`docker info`) and, if not, stops with the clear error "Docker is not running" (spec 11);
      - builds `create_app(store, config.webhook_secret, allowed_owner())`;
      - starts `Worker(...).start()`.
    - Without `--webhooks`, `serve` stays dashboard-only.
- [ ] **Step 1: Write failing tests:**
  - `test_parse_sse_events`: a ready event, a comment line and a two-line data field.
  - `test_relay_body_matches_github_bytes`: given raw bytes `b'{"action":"labeled","issue":{"title":"Prices over \xe2\x82\xb9 1,000","url":"https://api.github.com/x/y"}}'` signed with a secret, the smee data `{"body": json.loads(raw), "x-hub-signature-256": sig, ...}` passed through `github_body` gives bytes for which `verify_signature` is True.
  - `test_relay_forwards_headers`: uses MockTransports for both the smee stream and the target, and checks the target received the event, delivery and signature headers and the exact body.
  - In `tests/test_cli.py`:
    - `test_serve_webhooks_refuses_without_docker`, with Docker monkeypatched to be absent: exit code ≠ 0 and the message contains "Docker is not running".
    - `test_serve_webhooks_refuses_wrong_app_owner`.
- [ ] **Step 2: Run** `uv run pytest tests/test_relay.py tests/test_cli.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "smee relay and serve --webhooks with startup checks"`

---

### Task 6: Dashboard: live runs, jobs, sandbox log, benchmark page

**Files:**
- Modify: `repofix/web/app.py`, `repofix/web/templates/base.html`, `run.html`, `runs.html`, `repofix/web/static/style.css`
- Create: `repofix/web/templates/jobs.html`, `benchmark.html`, `_run_live.html`, `repofix/web/static/live.js`
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: the Task 3 and 4 store methods; `STATE_KIND` gains `IN_REVIEW: "neutral"` and `MERGED: "good"`.
- Produces:
  - Navigation in `base.html`: Runs · Jobs · Benchmark. Text links only, with the current page marked by `aria-current`.
  - `GET /runs/{id}/live`: an HTML partial (`_run_live.html`) containing the facts, timeline, proof gate, sandbox log and steps. `run.html` includes it inside `<div id="live">`.
  - `GET /runs/{id}/stream`: `text/event-stream`. It sends `event: changed` whenever `(state, len(events), len(steps), len(log))` changes, polling the store every second. It sends `event: done` and closes once the run is in `FINAL_STATES`, and closes after 30 minutes at most.
  - `GET /stream`: the same for the runs list; the signature is `(max run id, tuple of states)`.
  - `live.js`: on `changed`, it fetches the partial and replaces `#live`. On the runs page it reloads the table body from `GET /?partial=1`. No framework.
  - `GET /jobs`: a table of jobs (id, kind, repo#number, state, run link, detail, created) and recent deliveries (delivery id, event, received, outcome).
  - `GET /benchmark`: reads `results/*.json` if any exist (the format comes in M5). Until then it shows "No benchmark results yet. They are produced in milestone 5." and never shows sample numbers.
  - The sandbox log is a section in the run page: a `<pre>` of `run.log`, or "No sandbox log." when empty.
- [ ] **Step 1: Write failing tests:**
  - `test_nav_links_present`.
  - `test_run_live_partial_has_sections`: Timeline, Proof gate, Sandbox log and Agent steps.
  - `test_stream_ends_for_finished_run`: for a `PR_OPEN` run, the response's text contains `event: done`.
  - `test_jobs_page_lists_jobs_and_deliveries`.
  - `test_benchmark_page_empty_state`: with no `results/` files, the page shows the exact empty-state text and contains no `<table>`.
  - `test_runs_partial_returns_rows_only`.
- [ ] **Step 2: Run** `uv run pytest tests/test_web.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Follow the existing CSS: hairline borders, system font, monospace for ids, one accent colour, status as text. No gradients, emojis or rounded pastel cards.
- [ ] **Step 4: Run** `uv run pytest tests/test_web.py -q`. Expected: PASS. Then `uv run repofix serve` on the existing `data/` database and look at `/`, a run page, `/jobs` and `/benchmark` in a browser (screenshot or the owner's eyes), in light and dark. Expected: nothing overflows and no text collides.
- [ ] **Step 5: Commit** `git commit -m "Dashboard: live run updates, jobs page, sandbox log, benchmark page"`

---

### Task 7: Real end-to-end through the App, docs

**Files:**
- Create: `docs/milestones/M3.md`
- Modify: `README.md`

- [ ] **Step 1: Run** `uv run pytest -q`. Expected: all pass, with Docker running.
- [ ] **Step 2: Ask the owner** to register the App. Run `uv run repofix app-setup`; the owner opens the printed URL, creates the App on their account and installs it on `repofix-demo` only. Expected: `~/.config/repofix/app.env` exists with mode 600, and `check_app()` passes.
- [ ] **Step 3: Ask the owner** before the first webhook run. In `app.env`, set `REPOFIX_MODEL=fake`. Start `uv run repofix serve --webhooks` and `uv run repofix relay`. Then remove and re-add the `repofix` label on issue #1, from the owner's browser or with `gh` after their yes. Expected:
  - one job, then a run that reaches `PR_OPEN`;
  - a real draft PR `repofix/issue-1` on the private demo repo, authored by `repofix-…[bot]`, with 7 passed checks in the body;
  - the dashboard updating live.
- [ ] **Step 4:** Do the same with `REPOFIX_MODEL=ollama-llama3.1-8b` on one issue, if RAM allows. Otherwise record it as pending (spec 12, definition of done). Record the real outcome, whatever it is.
- [ ] **Step 5: Check** that no token is anywhere in `data/`, `runs/`, the server output or the PR, by running `grep -r "ghs_"` over `data/` and `runs/`. Expected: no matches.
- [ ] **Step 6: Write `docs/milestones/M3.md`** (real runs only: state, tokens, wall time, PR link) and update the README with the App setup steps, the two server commands and the dashboard pages.
- [ ] **Step 7: Commit** `git commit -m "M3 record: webhook runs through the GitHub App"`
