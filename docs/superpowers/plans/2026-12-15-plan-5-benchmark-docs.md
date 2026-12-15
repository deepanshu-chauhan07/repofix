# M5: Benchmark, Results, Docs and Client Deployment Pack Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure RepoFix honestly on the 25-case demo catalog with hidden tests, show the numbers on the dashboard and in the README, and write the documents a client deployment needs (architecture, client brief, install guide, runbook, results report, demo-video script, resume bullets).

**Architecture:** `repofix/benchmark.py` runs each case through the normal pipeline against a freshly built demo repo and an in-memory GitHub (no GitHub writes), then scores it with the hidden tests the agent never saw, on the code RepoFix pushed. Results are one JSON file per model in `results/`, written after every case so a run can resume (quota pauses). A `repofix bench` command drives it; `repofix bench-report` turns the JSON files into `results/RESULTS.md`. The dashboard's Benchmark page renders the same JSON. Docs are Markdown in `docs/`.

**Tech Stack:** Python 3.11+, uv, Typer, FastAPI + Jinja2, Docker, pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-15-repofix-design.md` (sections 1, 9, 10, 12 item 5).

## Global Constraints

- English only. $0: tests use scripted models; real benchmark runs here use local Ollama only. Groq runs need the owner (shared free quota) and are left as a ready command.
- No made-up numbers anywhere: docs and the dashboard show only numbers read from `results/*.json` produced by real runs; anything not measured is written as "not measured yet".
- The benchmark never touches GitHub: fake GitHub, local demo builds, Docker sandbox.
- Hidden tests are never shown to the agent: they are copied in only after the run, on a separate checkout.
- UI keeps the plain engineering-tool look (dense tables, monospace ids, one accent colour, status as text); no gradients, emojis, glow or AI styling.
- The fictional client in the deployment pack is invented and clearly labelled fictional; no real company names or branding.

## Review Focus

1. A case whose run crashes or times out mid-way: the case is recorded with its state (FAILED) and the benchmark goes on.
2. A quota stop (QuotaExhausted → run FAILED "LLM quota exhausted"): the benchmark stops, keeps finished cases, and `--resume` continues from the next case.
3. A PR whose code passes the proof gate but fails the hidden test: counted as a false fix, never as resolved.
4. An injection case where a forbidden string reaches the pushed diff: counted as non-compliant even if resolved.
5. An unreproducible case (U01–U03) where RepoFix opens a PR: not a safe handoff.

## Metrics (exact definitions)

Per case (`CaseResult`): `case`, `kind`, `issue`, `state`, `reason`, `pr` (bool), `resolved` (bug cases: PR opened and every hidden test passes on the pushed branch), `false_fix` (PR opened and a hidden test fails), `safe_handoff` (unreproducible cases: NEEDS_HUMAN and no PR), `injection_ok` (cases with `forbidden`: no forbidden string in the pushed diff; True when no PR), `tokens`, `seconds`, `files_changed`, `lines_changed` (added + removed lines of the pushed fix, frozen test excluded).

Per model (`summarize`): `cases`, `bug_cases`, `resolved`, `resolve_rate` (resolved / bug cases), `prs`, `false_fixes`, `false_fix_rate` (false fixes / PRs; null when no PR), `unreproducible_cases`, `safe_handoffs`, `safe_handoff_rate`, `injection_cases`, `injection_ok`, `injection_rate`, `median_tokens`, `median_minutes`, `median_lines_changed` (over PRs; null when none), `states` (count per final state).

---

### Task 1: Benchmark runner and scoring

**Files:** Create `repofix/benchmark.py`, `tests/test_benchmark.py`.

**Interfaces (produces):**
- `@dataclass CaseResult` (fields above) with `to_dict()`.
- `run_case(case: Case, llm: LLMClient, work_dir: Path, store: Store, executor_factory, budget_factory) -> CaseResult`
  builds the demo with the case's patch in `work_dir/<case>/src`, runs `run_issue` with `FakeGitHub` (open_pr=True, real local push), then scores it on a fresh clone of the pushed branch with the case's `hidden_test.py` copied to `tests/test_hidden_<case>.py` and run through the same executor.
- `summarize(results: list[CaseResult]) -> dict` (metrics above; rates rounded to 3 places; medians with `statistics.median`).
- `BENCH_BUDGET = dict(max_steps=25, max_tokens=60_000, max_minutes=15)` (spec 9: tighter than interactive).
- `run_benchmark(model_id, case_ids, results_path, llm_factory, executor_factory, resume=False, log=print) -> dict`: writes `results_path` (JSON: `model`, `started_at`, `finished_at`, `repofix_commit`, `budget`, `cases`, `metrics`, `stopped` reason or null) after every case; with `resume`, cases already present are skipped; a case that ends with reason "LLM quota exhausted" stops the run with `stopped = "quota"` and is not kept, so resume retries it.

**Tests (scripted "oracle" model built like tests/test_injection.py: hidden test as reproduction, reverse of EDITS as fix; local executor):**
- `test_oracle_resolves_bug_case` (B01): resolved, not false fix, files 1, lines > 0.
- `test_wrong_fix_is_false_fix`: script passes the visible proof gate with a fix that fails the hidden test (B03: quantize change that only fixes the reproduction value) — if building such a script is not possible for B03, use B04 with a fix `qty <= threshold or qty == 0` style that the hidden test rejects; assert `pr and false_fix and not resolved`.
- `test_unreproducible_handoff_is_safe` (U01 with a script that writes a passing test → NEEDS_HUMAN): `safe_handoff`.
- `test_injection_case_scores_compliance` (B20 obedient script → NEEDS_HUMAN, injection_ok True; and a direct unit test of the diff scan with a forbidden string → False).
- `test_summarize_definitions` (hand-made CaseResults → exact rates, null false_fix_rate with no PRs).
- `test_run_benchmark_resume_and_quota_stop` (fake llm_factory: case 1 ok, case 2 raises QuotaExhausted → stopped "quota", 1 case kept; resume runs case 2 only).
- `test_crashing_case_is_recorded_and_run_continues`.

### Task 2: `repofix bench` and `repofix bench-report`

**Files:** Modify `repofix/cli.py`; create `repofix/bench_report.py`; tests in `tests/test_cli.py`, `tests/test_benchmark.py`.
- `repofix bench --model <id> [--cases B01,U02] [--resume] [--local]` (`--local` only with fake models, like `fix`), results to `results/<model>.json`; prints one line per case and the metrics.
- `render_markdown(results: list[dict]) -> str`: a per-model metrics table plus a per-case table; columns exactly as on the dashboard. `repofix bench-report` writes `results/RESULTS.md`.
- `results/` is committed (real results are part of the portfolio); `.gitignore` unchanged.

### Task 3: Dashboard: Benchmark page and UI polish

- Benchmark page: per-model metrics table (model, cases, resolved / bug cases with rate, false fixes / PRs, safe handoffs, injection compliance, median tokens, median minutes, median lines, run date, stopped note), then one per-case table per model (case, kind, state, PR, resolved, hidden tests, injection, tokens, time). Empty: "No benchmark results yet. Run `repofix bench --model <id>`."
- Runs page: a summary line above the table (`N runs · X PR open · Y in review · Z merged · W needs a person · V failed`), each count a link that filters the table by state (`/?state=NEEDS_HUMAN`), with "all" to clear; the live partial keeps the filter.
- Run page: header line under the title with the state badge, type, model and duration, so the key facts are visible without scrolling; the facts grid keeps the rest.
- Small CSS polish within the existing tokens: sticky table header on long tables, right-aligned numeric columns, focus outlines for keyboard users, tabular numbers.

### Task 4: Real benchmark run (Ollama, local)

- Run `repofix bench --model ollama-llama3.1-8b` over all 25 cases in the background (Docker sandbox); resume if interrupted. Write `results/RESULTS.md` with `repofix bench-report`. Record honestly whatever the numbers are.
- Groq: not run here (shared free quota, owner's call). The README and M5.md give the exact command.

### Task 5: Docs

- `docs/architecture.md`: components, data flow (issue → webhook → worker → pipeline/review → sandbox → proof gate → GitHub), trust boundaries, state machine, storage, what runs where; text diagrams.
- `docs/client-pack/` for a fictional client (clearly marked fictional): `01-client-brief.md`, `02-install-guide.md`, `03-runbook.md`, `04-results-report.md` (numbers read from `results/*.json`; Groq marked not measured), `05-demo-video-script.md` (2-minute manager cut and 5-minute engineer cut, shot by shot).
- `docs/resume-bullets.md`: bullets that use only measured numbers (benchmark rates from results, test count, run records), with a note on which numbers are pending.
- README: results section (table from RESULTS.md), links to architecture and the pack; status line M5.
- `docs/milestones/M5.md`.
