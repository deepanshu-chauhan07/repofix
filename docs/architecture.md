# RepoFix architecture

RepoFix turns a GitHub issue into a tested draft pull request. A person always merges. This page explains how the parts fit together. Each section is short enough to read before a design review.

## Components

```
                 GitHub (issues, PRs, reviews)
                    │  webhook (HMAC-signed)          ▲  REST + git push (App installation token)
                    ▼                                  │
 smee.io relay ─► repofix serve --webhooks ───────────┘
                    │
     ┌──────────────┼───────────────────────────────┐
     │  web/app.py  │ dashboard + POST /webhook      │   records delivery, dedupes, enqueues; never runs work
     │  webhooks.py │ signature, routing rules       │
     │  worker.py   │ one job at a time from SQLite  │
     │  pipeline.py │ fix run                        │──► Docker sandbox (tests only)
     │  review.py   │ review round                   │──► LLM (LiteLLM: Groq / Ollama / scripted fake)
     │  store.py    │ SQLite: runs, events, steps,   │
     │              │ jobs, deliveries               │
     └──────────────┴───────────────────────────────┘
```

| Module | Responsibility |
|---|---|
| `pipeline.py` | The fix run: triage, clone, policy, baseline, reproduce, fix, proof gate, push, draft PR. |
| `review.py` | One review round on an existing RepoFix PR. |
| `agent.py` | The tool-calling loop, with step, token and time budgets. |
| `tools.py` | The only actions the model has: `read_file`, `search`, `list_dir`, `write_test`, `edit_file`, `run_tests`, `ask_human`, `finish`. They are path- and policy-guarded. |
| `proof.py` | The reproduction check and the eight-check proof gate. |
| `policy.py` | The `.repofix.yml` model, read from git at a fixed commit. |
| `executor.py` | Runs pytest in Docker (`--network none`, 1 GB, 2 CPUs, 256 pids, uid 1000) on a throwaway copy without `.git`. |
| `workspace.py` | The per-run clone, the frozen test, the fix diff and the revert. |
| `github.py` | The REST client, the owner guard, the fixed set of write actions, and a fake for tests. |
| `benchmark.py`, `bench_report.py` | The 25-case benchmark, scored with hidden tests, and its report. |
| `web/` | Server-rendered dashboard: runs (live), jobs, policy, benchmark. |

## Data flow: issue to draft PR

```
issue labelled "repofix"
  → webhook: signature ok? repo owned by the owner? not from a bot? new delivery?
  → job queued (one active run per issue)
  → worker → pipeline.run_issue
      RECEIVED
      → triage (model): bug report?                              no → NEEDS_HUMAN + comment
      TRIAGED
      → clone default branch, pin base commit
      → PR branch already exists?                                yes → NEEDS_HUMAN (never overwrite a PR)
      → read .repofix.yml at the base commit                     invalid → NEEDS_HUMAN
      → build sandbox image, run the suite twice (stable / flaky tests)
      SANDBOX_READY
      → agent writes a reproduction test; it must FAIL with an assertion
      REPRODUCED                                                 can't → NEEDS_HUMAN
      → freeze the test; agent edits source code only
      PATCHED
      → proof gate: 8 checks, full suite 3 times                 any fails → NEEDS_HUMAN
      VERIFIED
      → commit as the App's bot, push repofix/issue-N (no force), open a DRAFT PR
      PR_OPEN
```

A review round starts from a "Request changes" review by the owner, an org member or a collaborator:

```
review submitted
  → webhook → job → worker
      parent run MERGED, PR closed, or review is not "changes requested" → skipped
      rounds used ≥ review_rounds → NEEDS_HUMAN + comment (no model call)
  → clone the PR branch as it is (people's commits included)
  → policy from the default branch, baseline at the parent run's pinned base
  → agent (review text as untrusted data) edits source, or calls ask_human
  → proof gate on the whole PR; checks on what RepoFix wrote cover only this round
  → one normal commit on top, pushed without force; reply on the PR
```

## State machine

```
RECEIVED → TRIAGED → SANDBOX_READY → REPRODUCED → PATCHED → VERIFIED → PR_OPEN → IN_REVIEW → MERGED
    └──────────┴────────────┴─────────────┴───────────┴──────────┴──→ NEEDS_HUMAN   (expected stop: a person decides)
    └──────────┴────────────┴─────────────┴───────────┴──────────┴──→ FAILED        (infrastructure error, quota, crash)
```

`NEEDS_HUMAN` is a normal outcome, not an error. It always comes with a reason, a comment on the issue or PR, and the `needs-human` label.

## Trust boundaries

| Boundary | What crosses it | Control |
|---|---|---|
| GitHub → server | webhook payloads | HMAC signature; owner-only repos; bot events dropped; dedupe by delivery id and body hash |
| Issue, review, file and test text → model | untrusted text | wrapped in `<untrusted_…>` blocks with tag escaping; the model has no shell, network or GitHub |
| Model → workspace | file edits | path guard (no `.git/`, no symlinks out, no tests or pytest config in the fix phase), `.repofix.yml` allowed/blocked paths and file limit |
| Workspace → sandbox | target-repo code | Docker, no network, resource limits, non-root, a copy without `.git` |
| Workspace → GitHub | branch, PR, comment, label | only after the proof gate (which also scans the reproduction test that ships in the PR); draft PR only; no force push; never merges |
| Secrets | GitHub tokens, App key, webhook secret, LLM keys | outside the repo (`~/.config/repofix/`, `.env`), never in logs, errors, the database or `.git/config` |

## Storage

- `data/repofix.db` (SQLite): runs (state, reason, diff, proof checks, tokens, policy, run type), events (state history), steps (every tool call), jobs and deliveries. `data/bench.db` holds benchmark runs separately.
- `runs/run-<id>-<suffix>/ws`: each run's clone. Kept after the run for inspection.
- `results/<model>.json`: one file per benchmark model, rewritten after every case. `results/RESULTS.md` is generated from them.
- `.cache/llm.sqlite`: the LLM response cache, so a repeated or resumed benchmark does not spend quota twice on identical prompts.

## What runs where

| Where | What |
|---|---|
| The operator's machine (or one small VM) | `repofix serve --webhooks`, the worker, SQLite, git, Docker |
| Docker containers | only the target repo's tests, one container per test run |
| GitHub | the repo, issues, the RepoFix App (issues, pull requests and contents write; metadata read) |
| LLM provider | Groq (free tier) or a local Ollama; `fake` replays scripts for tests and demos |
| smee.io | webhook relay for a machine without a public URL. It is public, so use it only for repos whose issues may be read that way |
