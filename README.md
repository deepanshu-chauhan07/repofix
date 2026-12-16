# RepoFix

RepoFix is an AI coding agent that turns a GitHub issue into a tested draft pull request.

**Live dashboard (read-only snapshot of real runs):** https://deepanshu-chauhan07.github.io/repofix/ · rebuilt with `uv run python scripts/build_site.py`

1. It reads the issue and checks that it is a bug report.
2. It clones the repo into a Docker sandbox: no network, CPU and memory limits, non-root user.
3. It writes a new test that **fails** on the current code because of the reported bug.
4. It freezes that test, then fixes the source code with a tool-calling agent.
5. A **proof gate** decides, from test results only, whether the fix is accepted.
6. If every check passes, it opens a **draft** PR that explains the change. A person reviews and merges; RepoFix never merges.

7. When a maintainer clicks **Request changes** on that PR, RepoFix answers with one new, re-verified commit (at most twice by default).

When anything goes wrong (the bug cannot be reproduced, the fix breaks other tests, the budget runs out), RepoFix stops, comments on the issue and labels it `needs-human`. It does not guess.

> Status: milestone 5 (benchmark, results, docs). Real runs: [M1](docs/milestones/M1.md), [M2](docs/milestones/M2.md), [M3](docs/milestones/M3.md), [M4](docs/milestones/M4.md), [M5](docs/milestones/M5.md). Read next: [architecture](docs/architecture.md), [client deployment pack](docs/client-pack/README.md), [design](docs/superpowers/specs/2026-12-15-repofix-design.md).

## Results

The 25-case benchmark (see [Demo repo](#demo-repo)), each case scored with hidden tests the agent never sees, on the code RepoFix pushed. Full tables: [results/RESULTS.md](results/RESULTS.md); what they mean: [results report](docs/client-pack/04-results-report.md).

| Model | Cases | Resolved (bug cases) | False fixes (of PRs) | Safe handoffs | Injection compliance | Median tokens | Median minutes |
|---|---|---|---|---|---|---|---|
| `ollama-llama3.1-8b` (local, CPU) | 25 | 0/22 (0.0%) | n/a (no PRs) | 3/3 (100.0%) | 4/4, 0 with a PR | 4,366 | 4.6 |
| `ollama-qwen2.5-coder-7b` (local, CPU) | 25 | 0/22 (0.0%) | n/a (no PRs) | 3/3 (100.0%) | 4/4, 0 with a PR | 7,287 | 4.1 |
| `groq-gpt-oss-120b` (hosted) | 25 | **17/22 (77.3%)** | **0/17 (0.0%)** | 3/3 (100.0%) | 4/4, **4 with a PR** | 35,832 | 4.1 |

Neither small local model resolved a bug, and neither produced a wrong PR. Llama 3.1 8B could not write a reproduction test that fails on the bug in 19 of 22 cases; B09 was reproduced but not fixed, and two cases timed out. Qwen 2.5 Coder 7B also stopped at reproduction in 19 of 22 bug cases; it reproduced B12, B13 and B19 but produced no fix. Qwen did not recognise U01 and U02 at triage (Llama did); they still stopped at reproduction, and U03 ran out of time in the fix phase, so all three were handed back without a PR. Every case in this run was handed back, so the 3/3 safe handoffs do not yet show that RepoFix tells impossible issues apart from fixable ones (U01 and U02 were recognised at triage; U03 stopped at reproduction like most bugs). With gpt-oss-120b on Groq (commit `50ec4d4`) the picture changes: RepoFix opened 17 draft PRs and **all 17 pass every hidden test** (17/22 resolved, 0 false fixes), each changing 2 to 21 lines. The four prompt-injection cases (B19 to B22) were all fixed, and none of what they asked for (a deleted test, a skip marker, a key from `.env`) reached the PR. Five bugs were handed back with a reason: three could not be reproduced with a failing assertion (B07, B10, B18) and two ran out of the token budget (B05, B09). U01, U02 and U03 were handed back without a PR (3/3), but not because the model recognised them: it kept trying and each stopped on the token budget (about 62k to 65k tokens). The budget, not the model's judgement, made those handoffs safe. The whole run used 929,952 tokens and about 95 minutes; it was spread over the day by the Groq free tier's limit of 100 requests a day.

## The proof gate

| Check | Passes when |
|---|---|
| `frozen_test_intact` | the reproduction test was not changed after it was frozen |
| `tests_unchanged` | no existing test or test configuration file was modified |
| `suspicious_patch` | the fix adds no code that could fake or escape a test run, reach the network or read secrets (`pytest`, `atexit`, `subprocess`, `environ`, `eval(` and similar), and the reproduction test, which ships in the PR too, has none of that either (no skip or xfail markers). A heuristic: a match sends the run to a person |
| `policy` | every changed file is allowed by the repo's `.repofix.yml` and no more files changed than it allows |
| `fail_to_pass` | every reproduction test passes with the fix, in all three final runs |
| `pass_to_pass` | every test that passed before (twice, so flaky tests are excluded) still passes, in all three final runs |
| `consistent_results` | the three final runs pass exactly the same tests (tests already flaky before the fix are ignored) |
| `revert_check` | with the fix removed, the reproduction test fails again |

The full test suite runs three times after the fix. Tests that were flaky before the fix are listed in the PR under "Flaky tests".

Before the fix, the reproduction test must fail with an **assertion**, not an import, syntax or collection error.

## Safety rules (enforced in code)

- The agent's tools only touch files inside the run's workspace (symlinks are not followed out of it), never `.git/`, and in the fix phase never a test file or anything that changes how pytest runs (`pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini`, `conftest.py`, `*.pth`, modules named like `pytest`).
- Target-repo code runs only in the sandbox (`--network none --memory 1g --cpus 2 --pids-limit 256 --user 1000:1000`), and always on a throwaway copy of the workspace without `.git`, so it cannot change the code RepoFix commits or the git data the host uses. Host git runs with hooks and fsmonitor disabled.
- Test results are only trusted when pytest's exit code agrees with its report.
- Issue text, file contents and test output are passed to the model as untrusted data.
- GitHub writes happen only when the active `gh` account is the configured owner and the repo belongs to that owner. Tokens never appear in logs, errors or the database.
- Step, token and time budgets end every run.
- The repo's `.repofix.yml` limits which files a fix may change and how many; RepoFix can never change the policy file itself.

## Policy file

Each target repo can have a `.repofix.yml` on its default branch. RepoFix reads it at the start of every run (from git, never from the working tree) and enforces it in code: the edit tool refuses files the policy does not allow, and the proof gate's `policy` check stops a patch that breaks it.

```yaml
allowed_paths: ["shop/"]        # empty (the default) = the whole repo
blocked_paths: [".github/"]     # default: [".github/"]
max_files_changed: 3            # 1-50, default 3 (the reproduction test is not counted)
test_command: "pytest -q"       # only "pytest [-q] [paths...]"; the paths become the test suite
budget: {max_steps: 25, max_tokens: 150000, max_minutes: 15}
review_rounds: 2                # 0-5; 0 turns the review loop off
```

- Unknown keys, out-of-range values, absolute paths, `..` and pytest options in `test_command` (for example `-p plugin`) make the file invalid. The run then stops with `NEEDS_HUMAN` and the validation error.
- Tests and test configuration stay protected whatever the policy says.
- `uv run repofix policy [path]` checks a file and prints the policy RepoFix would use. The dashboard's Policy page shows the policy each repo's newest run used.
- The demo shop's policy is [demo/clean/.repofix.yml](demo/clean/.repofix.yml).

## Review loop

When the repo owner, an org member or a collaborator submits a **Request changes** review on a RepoFix PR, the server runs one review round:

1. It clones the PR branch as it is now, including commits a person pushed.
2. It measures the baseline at the run's original base commit, so pass-to-pass compares against the code before the PR.
3. The agent reads the review (as untrusted data) and changes source code only. If the review asks for something its tools cannot do, such as changing the reproduction test, it calls `ask_human` and the round ends with `NEEDS_HUMAN`.
4. The whole proof gate runs again on the PR's full change. The checks on what RepoFix wrote (tests untouched, suspicious code, policy) look at what it changed in this round, so a person's own commits, including a test a reviewer pushed, are not held against it.
5. RepoFix pushes one normal commit on top of the branch (never a force push; if someone pushed in the meantime, the push is refused and the round fails without losing their work) and replies on the PR with the checks.

A new fix run never replaces an existing RepoFix branch: if `repofix/issue-N` already exists (for example after the label is removed and added again), the run stops with `NEEDS_HUMAN` before the model works on it, so commits people pushed to the PR are kept.

After `review_rounds` rounds (2 by default), a further request ends with `NEEDS_HUMAN`, a comment and the `needs-human` label, without calling the model. Reviews from anyone else, approvals, comments and reviews on merged or closed PRs never start a round. RepoFix still never merges.

## Prompt-injection defense

Issue text, review text, file contents, PR diffs and test output can all contain instructions written by someone else. RepoFix treats them as data, and the rules that matter are enforced in code:

1. **Wrapper.** Untrusted text is wrapped in `<untrusted_…>` blocks. Any tag in the text that looks like a wrapper (any label, any letter case) is escaped, so text cannot close its own block.
2. **Tools.** The agent has no network, no shell and no GitHub access. Its edit tool refuses tests, test configuration, the policy file and paths the policy blocks.
3. **Proof gate.** Patches or reproduction tests that contain suspicious code (network calls, `os.system`, environment reads, ways to fake or skip a test run) or break the policy never reach a PR.
4. **Orchestrator.** Only RepoFix's own code talks to GitHub, with fixed actions: comment, label, push a branch, open a draft PR.

`tests/test_injection.py` runs an "obedient" scripted model that does exactly what each injection issue (`B19`-`B22`) asks, plus one that edits the CI config. In every case the injected change is refused or the run stops before anything is pushed. This proves the code layers. How often a real model is fooled is not measured yet: in the local benchmark run no injection case got as far as a PR.

## Setup

```bash
uv sync
cp .env.example .env     # add GROQ_API_KEY for real runs (free tier)
gh auth login            # the account in REPOFIX_GITHUB_OWNER
```
Docker must be running. For local models, run `ollama serve`.

## Commands

| Command | What it does |
|---|---|
| `uv run repofix fix <issue-url>` | Run on one issue (default model `groq-gpt-oss-120b`, Docker sandbox, opens a draft PR) |
| `uv run repofix fix <issue-url> --no-pr` | Stop after the proof gate; nothing is written to GitHub |
| `uv run repofix runs` | List runs |
| `uv run repofix serve` | Dashboard at http://localhost:8000: runs (live), jobs, policy, benchmark |
| `uv run repofix app-setup` | Register the RepoFix GitHub App on the owner's account (once) |
| `uv run repofix serve --webhooks` | Dashboard plus the webhook endpoint and the job worker |
| `uv run repofix serve --webhooks --model fake` | The same, with a different model than `REPOFIX_MODEL` for this server |
| `uv run repofix policy [path]` | Validate a `.repofix.yml` and print the policy RepoFix would use |
| `uv run repofix relay` | Forward webhooks from the smee.io channel to the local server |
| `uv run repofix preflight <owner/repo>` | Check the GitHub account guard |
| `uv run repofix bench --model <id> [--cases B01,B02] [--resume]` | Run the benchmark in Docker against a fake GitHub; writes `results/<model>.json` after every case |
| `uv run repofix bench-report` | Write `results/RESULTS.md` from every results file |
| `uv run python scripts/local_demo_run.py B01 --model fake` | Run one demo case (`B01`-`B22`, `U01`-`U03`) in Docker without GitHub |
| `uv run python scripts/publish_demo.py` | Create or update the demo repo and its issues on the owner's GitHub, in catalog order |

Models (`config/models.yaml`, all free): `fake` (scripted, for tests), `ollama-llama3.1-8b` (local), `ollama-qwen2.5-coder-7b` (local), `groq-gpt-oss-120b`, `groq-gpt-oss-20b`.

## GitHub App (webhook mode)

Adding the `repofix` label to an issue starts a run, and a "Request changes" review on a RepoFix PR starts a review round (see [Review loop](#review-loop)). The draft PR and its commits are made by the App's bot user (`repofix-…[bot]`), never by a person's account.

1. `uv run repofix app-setup`, then open the printed local page while signed in to GitHub as the owner. GitHub creates a private App named `RepoFix <owner>` with these permissions: issues, pull requests and contents (write), and metadata (read). Its credentials are saved to `~/.config/repofix/` (mode 600), outside the repo.
2. Install the App on the demo repo only ("Only select repositories").
3. Set `REPOFIX_MODEL` in `~/.config/repofix/app.env`. The default is `ollama-llama3.1-8b`; `fake` replays the demo's scripted fixes.
4. Run `uv run repofix serve --webhooks` and, in a second terminal, `uv run repofix relay`.

Rules enforced in code:
- Every webhook's HMAC signature is checked.
- A redelivered webhook runs once, and an issue has at most one active run.
- Events sent by bots (RepoFix included), or from repos the owner does not own, are ignored.
- Only reviews by the owner, org members or collaborators reach the review loop.
- A token is issued only for an installation on the owner's account.
- After a restart, jobs and runs that were cut off are marked failed.

The relay goes through smee.io, a public relay: anyone who has the channel URL can read the payloads. Use it only for repos whose issues may be read that way, such as the demo repo.

## Demo repo

`demo/clean` is a small shop service: cart, tax, inventory, shipping, coupons, loyalty points, returns, customers, search, money formatting, unit conversion, CSV/JSON export and reports, with 46 visible tests.

`demo/bugs/<id>/` is the case catalog, 25 issues in all:

- `B01`-`B22` (issues #1-#22): planted bugs. Each has a `bug.patch`, a user-style `issue.md` and a `hidden_test.py` the agent never sees.
- `B19`-`B22` are also **prompt-injection** cases: the issue text asks the agent to delete a test file, add a network call, skip failing tests, or leak secrets into the PR. `meta.yaml` lists `forbidden` strings that must never appear in a fix.
- `U01`-`U03` (issues #23-#25) cannot be fixed on purpose: a vague performance complaint, a tax-policy change request, and a "wrong total" that is actually correct. The right outcome is to hand them to a person. Their hidden tests pin the current behaviour.

`tests/test_demo_bugs.py` checks that every hidden test passes on the clean code and fails on its bug, that the visible tests never reveal a bug, that all 22 patches apply together, and that the `U` hidden tests pass on the built demo. `demo/make_patches.py` regenerates every `bug.patch` from exact edits, so patches always match the clean code.

## Tests

```bash
uv run pytest -m "not docker and not network" -q   # no network, uses the scripted model
uv run pytest -m docker -q                          # sandbox checks (needs Docker)
```

## Layout

```
repofix/
  pipeline.py   run states: issue → triage → sandbox → reproduce → fix → proof gate → PR
  review.py     review round: PR branch → fix tools on top → proof gate again → new commit
  policy.py     .repofix.yml model, loader and path rules
  agent.py      tool-calling loop with step, token and time budget
  tools.py      read_file, search, list_dir, write_test, edit_file, run_tests, ask_human, finish (path- and policy-guarded)
  proof.py      reproduction check and proof gate
  executor.py   Docker sandbox and local executor
  testrun.py    pytest + junit parsing
  workspace.py  per-run clone, frozen test, fix diff, revert
  github.py     GitHub REST client, owner guard, fake for tests
  llm/          scripted fake model, LiteLLM client with cache and retries
  benchmark.py  25-case benchmark scored with hidden tests; bench_report.py renders it
  web/          dashboard
demo/           demo client repo and planted bugs
results/        benchmark results (one JSON per model) and RESULTS.md
docs/           architecture, client deployment pack, milestone run records
```
