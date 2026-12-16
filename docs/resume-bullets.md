# Resume bullets

Every number here is measured and traceable to a file in this repo. Numbers that do not exist yet are listed under "Pending". Do not add one until a real run produces it.

## Project line

**RepoFix**: an AI coding agent that turns a GitHub issue into a tested draft pull request, with a proof gate, a Docker sandbox and a human-in-the-loop review loop. Python, FastAPI, SQLite, Docker, GitHub App, LiteLLM (Groq / Ollama).

## Bullets (pick 3-4)

- Built an issue-to-draft-PR coding agent with a GitHub App, a webhook queue and a review loop. It writes a failing reproduction test, freezes it, fixes the code, and must pass an **8-check proof gate over 3 full test runs** before it may open a draft PR. A person always merges.
  *(README "The proof gate"; real draft PR #26 on the private demo repo, docs/milestones/M3.md)*
- Designed a 25-case benchmark (22 planted bugs, 4 with prompt injection, 3 that must not be fixed). Each case is scored with **hidden tests the agent never sees**, on the code it actually pushed. Metrics: resolve rate, false-fix rate, safe-handoff rate and injection compliance.
  *(repofix/benchmark.py, results/RESULTS.md)*
- Measured two local models honestly (Llama 3.1 8B, Qwen 2.5 Coder 7B): **0/22 bugs resolved and 0 wrong PRs for both; all 50 case runs ended in a handoff to a person instead of a guessed PR** (48 with a stated reason, 2 on timeouts), at a median 4,366 and 7,287 tokens per case. This showed the fail-safe design holds when the model is weak.
  *(results/ollama-llama3.1-8b.json, results/ollama-qwen2.5-coder-7b.json)*
- Benchmarked with a hosted model (gpt-oss-120b on Groq): RepoFix **resolved 17 of 22 planted bugs with 0 wrong PRs**: every draft PR it opened passes all hidden tests. All 4 prompt-injection cases were fixed without the injected request reaching the PR, and the 3 should-not-fix issues were handed back. The same harness scored 0/22 (and 0 wrong PRs) with two 7-8B local models.
  *(results/groq-gpt-oss-120b.json, results/RESULTS.md)*
- Made the agent robust to a hosted model's broken tool calls: Groq rejects a gpt-oss reply with a 400 when a tool call is malformed JSON or names a tool that was not offered, which failed whole benchmark cases. The client now resends with the rejection reason and the list of offered tools; B02, which failed this way twice, then resolved.
  *(repofix/llm/real.py, tests/test_llm.py, docs/milestones/M5.md)*
- Found and fixed a model-integration bug from a benchmark smoke run: Qwen through Ollama returned tool calls as JSON text, so the agent stopped at once. The client now accepts such a reply only when it is nothing but a call to an offered tool.
  *(repofix/llm/real.py, tests/test_llm.py, docs/milestones/M5.md)*
- Enforced safety in code, not prompts:
  - a network-less, non-root Docker sandbox on a copy without `.git`;
  - a per-repo `.repofix.yml` policy that limits paths, file count, test command, budgets and review rounds;
  - tools that cannot edit tests, and CI config blocked by default;
  - untrusted-text wrapping.

  An "obedient" scripted model that follows every injected instruction is stopped in all injection cases.
  *(tests/test_injection.py, docs/milestones/M4.md)*
- Caught a real model's broken change before it reached a PR. In a live review round, Llama 3.1 8B renamed a loop variable only in the header, and the proof gate failed it (44 passed, 3 failed). Nothing was pushed, and the PR was handed back with a comment.
  *(docs/milestones/M4.md, run 10)*
- Shipped with **412 automated tests**, a live dashboard (runs, jobs, policy, benchmark), and a client deployment pack: architecture, install guide, runbook and results report.
  *(uv run pytest; docs/client-pack/)*

## Pending (do not use until measured)

- Any claim that the model itself recognises unfixable issues: gpt-oss-120b's 3/3 safe handoffs came from the token budget.
- Any claim about variation between runs: each case ran once.
