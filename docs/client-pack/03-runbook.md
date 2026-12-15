# Runbook

> For the engineers operating RepoFix at Larkfield Outdoor (fictional client). Commands and states are real.

## Daily use

- Label a bug issue `repofix` to start a run. One issue has at most one active run.
- Review RepoFix PRs like any other PR. To ask for a change, submit **Request changes**. Comments and approvals do not start a round.
- Watch the dashboard (`http://localhost:8000`): **Runs** (filter by state), **Jobs** (webhook queue), **Policy** (the policy each repo's newest run used) and **Benchmark**.

## What each final state means

| State | Meaning | What to do |
|---|---|---|
| `PR_OPEN` | A draft PR passed all 8 checks | Review it. Merge or request changes |
| `IN_REVIEW` | Someone reviewed the PR. For "Request changes" the review round shows as its own run (type `review N`) | Follow the review round's run |
| `MERGED` | A person merged the PR | Nothing |
| `NEEDS_HUMAN` | RepoFix stopped on purpose. The reason is on the run page and in the issue comment | Read the reason (table below) |
| `FAILED` | Infrastructure problem: Docker, GitHub, model quota, a crash | See "Failures" |

## Common `NEEDS_HUMAN` reasons

| Reason starts with | Cause | Action |
|---|---|---|
| `triage: this looks like a …` | Not a bug report | Handle it by hand, or rewrite it as a bug report and relabel |
| `could not reproduce the bug` | No test fails with an assertion on the current code | Add exact steps, inputs and expected output to the issue, remove and re-add the label |
| `no fix was produced` | The agent stopped without a working change (budget or gave up) | Fix by hand; the run's steps show what it tried |
| `proof gate failed: …` | A check failed, e.g. `pass_to_pass` (broke another test) or `policy` | Fix by hand. The proof table names the check |
| `invalid .repofix.yml: …` | The policy file does not validate | `uv run repofix policy .repofix.yml`, fix, commit |
| `the branch repofix/issue-N already exists` | A PR for this issue may already be open | Request changes on that PR, or delete the branch to start over |
| `RepoFix has used its N review rounds` | Round limit reached | A person takes over the PR |

## Failures

| Symptom | Check | Fix |
|---|---|---|
| Nothing happens after labelling | Jobs page: is there a delivery? | Relay or proxy down. Restart `repofix relay` or check the App's webhook "Recent deliveries" |
| `FAILED` with `LLM quota exhausted` | Provider quota | Wait for the quota to reset, or switch `REPOFIX_MODEL` |
| `FAILED` with a Docker error | `docker info` | Start Docker. The sandbox image rebuilds on the next run |
| `FAILED` with `GitHubError` on push | Someone pushed to the branch during the round | Request changes again; nothing was lost |
| Dashboard down | `serve` process | Restart the service. Cut-off runs are marked failed on start |

## Stopping RepoFix

- **One repo:** remove the App from that repo in GitHub settings. Nothing else is needed.
- **Everything:** stop `repofix serve` and the relay. A run that was in progress is marked failed at the next start; jobs still queued run then.

## Maintenance

- **Back up:** `data/repofix.db` (run history). `runs/` holds per-run clones and can be deleted when old runs are no longer needed.
- **Rotate secrets:** generate a new private key and webhook secret in the App settings, replace them in `~/.config/repofix/`, restart. Rotate the Groq key in `.env`.
- **Upgrade:** `git pull && uv sync && uv run pytest -m "not docker and not network" -q`, then restart.
- **Change the policy:** edit `.repofix.yml` on the default branch. The next run reads it; no restart needed.
