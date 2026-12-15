# Client brief: Larkfield Outdoor (fictional)

> Fictional client, invented for this portfolio project. The product facts are real.

## Situation

Larkfield Outdoor runs a mid-size online shop for camping gear. Five engineers maintain a Python service for cart, pricing, tax, stock and shipping. Their tracker has about 40 open bug reports. Most are small: a rounding rule, a discount applied twice, an off-by-one in a stock check. Each takes an engineer half a day, and most of that time goes into reproducing the bug and writing a test, not into the fix.

The engineering lead, Priya (fictional), wants the small, well-described bugs to arrive as ready-to-review pull requests with a test that proves the bug and the fix. She does not want an agent that merges code, touches CI, or reads secrets.

## What RepoFix does for them

- An engineer adds the `repofix` label to an issue.
- RepoFix writes a test that fails because of the bug, fixes the source code, and proves the fix with eight checks over three full test runs.
- It opens a **draft** pull request that explains the root cause, the change and the evidence. An engineer reviews it and merges it. RepoFix never merges.
- If a reviewer clicks **Request changes**, RepoFix answers with one new, re-verified commit (at most twice by default).
- If it cannot reproduce the bug, cannot fix it within its budget, or any check fails, it stops. It comments on the issue with the reason and adds the `needs-human` label.

## Scope

| In scope | Out of scope |
|---|---|
| Python repos tested with pytest | Other languages or test runners |
| Bug reports with enough detail to reproduce | Feature requests, refactors, performance work |
| Changes inside `allowed_paths` from `.repofix.yml` | CI config, dependencies, tests, the policy file |
| Draft PRs and comments | Merging, releases, deployments |

## Guarantees (enforced in code, not in prompts)

- Target-repo code runs only in a Docker sandbox with no network.
- The agent cannot edit tests, test configuration or the policy file, nor `.github/` while it stays in `blocked_paths` (the default; keep it there).
- The reproduction test that ships in the PR is checked for network, shell, environment and skip tricks, like the fix itself.
- A fix that breaks any test that passed before never becomes a PR.
- Issue and review text is treated as untrusted data. Injected instructions ("delete this test", "add a network call") are refused by the tools and the proof gate.
- Every run has step, token and time limits.

## Success criteria for a four-week pilot

| Measure | Target | How it is measured |
|---|---|---|
| Labelled issues that end in a merged RepoFix PR | at least 30% | dashboard: merged runs / labelled issues |
| RepoFix PRs that are wrong (reverted or rejected for a wrong fix) | under 10% | reviewer notes on each PR |
| Unclear issues handed back with a clear reason | 100% | every `NEEDS_HUMAN` run has a reason and a comment |
| Engineer time per small bug | down from about 4 hours to under 1 hour of review | team estimate at the pilot review |

These are targets for the pilot, not measured results. The measured benchmark numbers are in the [results report](04-results-report.md).

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| A fix passes the tests but is still wrong | Draft PRs only, a human review on every PR, and the PR shows the evidence |
| The model follows instructions hidden in an issue | Code-level limits: tools, proof gate, policy. See the injection cases in the benchmark |
| Cost grows | Free model tiers or a local model; per-run token budgets in `.repofix.yml` |
| Webhook relay exposure | Use a private webhook URL for real repos; smee.io only for the demo |

## Timeline

| Week | Work |
|---|---|
| 0 | Install (half a day), `.repofix.yml` agreed with the lead, App installed on one repo |
| 1-4 | Pilot: engineers label suitable bugs; weekly 30-minute review of runs on the dashboard |
| 4 | Pilot review against the success criteria; go / adjust / stop |
