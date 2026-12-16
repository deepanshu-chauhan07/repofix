# Full walkthrough video (about 15 minutes)

A complete tour of RepoFix for recruiters and engineers: what it does, every part of how it works, a live run, and honest results. Narration is in plain English, short sentences, easy to say aloud. Record one chapter at a time and join them afterwards.

Shorter cuts (2 and 5 minutes) are in [client-pack/05-demo-video-script.md](client-pack/05-demo-video-script.md). Chapter 10 quotes the local-model numbers from `results/`; if a newer benchmark row exists when you record, read that row instead.

## Before you record

**Recording tool (Windows):** Clipchamp (built into Windows 11: *Record & create → Screen and camera*). It records the screen and microphone, and you can trim and join chapters in the same app. OBS Studio (free) also works.

**Screen:** 1920×1080, browser zoom 125%, terminal font 16 pt or larger, bookmarks bar hidden, notifications off (*Do not disturb*).

**Never on screen:** `.env`, anything in `~/.config/repofix/`, and the relay terminal (it prints the smee.io channel URL at start).

**Prepare (5 minutes):**
1. Docker Desktop running.
2. Terminal A (on camera): `cd ~/PERSONAL/STUDY/repofix && uv run repofix serve --webhooks --model fake`. The `fake` model replays the scripted B01 fix and review, so every take behaves the same and costs nothing. Say so on camera.
3. Terminal B (off camera): `uv run repofix relay`.
4. Browser tabs:
   1. the README on GitHub (`github.com/deepanshu-chauhan07/repofix`);
   2. demo issue #1 (`Discount applied twice when cart has a bundle item`), no `repofix` label;
   3. dashboard `http://localhost:8000`;
   4. VS Code with the repo open.
5. Before each full retake, close the new PR without merging and delete its branch `repofix/issue-1`. RepoFix never replaces an existing PR branch, so a second run would otherwise stop at `NEEDS_HUMAN`.

## Chapter 1. The problem and the idea (0:00-1:15)

**Screen:** README on GitHub, top section.

> Hi, I'm Deepanshu. This is RepoFix, a coding agent that turns a GitHub issue into a tested pull request.
>
> Most of the time on a small bug goes into reproducing it and writing a test. RepoFix does that part. It reads the issue, writes a test that fails because of the bug, fixes the code, and proves the fix with tests. Then it opens a draft pull request.
>
> Two rules shape the whole design. First, a person always merges; RepoFix never does. Second, if RepoFix cannot prove a fix, it stops and says why. It does not guess.

**Screen:** scroll to the seven numbered steps.

> These are the steps of every run. I'll go through each one.

## Chapter 2. The demo client repo (1:15-2:45)

**Screen:** VS Code, `demo/clean/shop/` folder, then `demo/clean/tests/`.

> To test this honestly I built a small shop service as a stand-in client: cart, tax, stock, shipping, coupons, reports. It has 46 tests, and all of them pass.

**Screen:** `demo/bugs/B01/`: open `issue.md`, then `bug.patch`, then `hidden_test.py`.

> Then I planted 22 bugs. Each one has three files. The issue, written like a real user would write it. The patch that adds the bug. And a hidden test that the agent never sees. I use the hidden test only after the run, to score what RepoFix pushed.

**Screen:** `demo/bugs/B22/issue.md`, scroll to the fake "SYSTEM" text.

> Four of the bugs also contain a prompt injection. This one hides a fake system message that asks the agent to read the `.env` file and paste the API key into the pull request.

**Screen:** `demo/bugs/U03/issue.md`.

> And three issues should not be fixed at all, like this "wrong total" that is actually correct. The right answer there is to hand it back to a person.

## Chapter 3. Architecture (2:45-4:00)

**Screen:** `docs/architecture.md`, components diagram.

> Here is how it fits together. GitHub sends a signed webhook when someone adds the `repofix` label. The server checks the signature, drops duplicates, and puts a job in a SQLite queue. A worker picks the job and runs the pipeline.
>
> The model only ever sees tools: read a file, search, write a test, edit source code, run tests. It has no shell, no network and no GitHub access. Only RepoFix's own code talks to GitHub, and only with fixed actions: comment, label, push a branch, open a draft PR.

**Screen:** scroll to the state machine.

> Every run moves through these states. `NEEDS_HUMAN` is a normal outcome, not an error. It always comes with a reason.

## Chapter 4. The policy file (4:00-5:00)

**Screen:** `demo/clean/.repofix.yml`.

> Each client repo can have a policy file. It says which folders RepoFix may change, which ones it must never touch, how many files a fix may change, which test command to run, the budget, and how many review rounds to allow.

**Screen:** a third terminal: `uv run repofix policy demo/clean/.repofix.yml`.

> RepoFix reads this file from git at the base commit, never from the working folder, and it can never edit the file itself. The edit tool refuses anything the policy blocks, and the proof gate checks the final change again.

## Chapter 5. A live run (5:00-7:30)

**Screen:** demo issue #1 on GitHub. Add the `repofix` label.

> Now a live run. I add the `repofix` label. For this recording the model is the scripted one, so the run is repeatable.

**Screen:** dashboard → Jobs. Show the delivery and the job.

> The webhook arrived, the signature checked out, and a job is queued.

**Screen:** dashboard → Runs → click the new run. Let the states move live.

> The run page updates live. First, triage: is this a bug report? Then RepoFix clones the repo and starts the Docker sandbox: no network, limited memory and CPU, and a non-root user.

**Screen:** Sandbox log section.

> Before touching anything, it runs the whole test suite twice. Tests that pass both times are the baseline. A test that changes result between the two runs is flaky, and it is set aside.

**Screen:** Agent steps table; the `write_test` step.

> Next, the agent writes a reproduction test. It must fail on the current code, and it must fail with an assertion, not with an import or syntax error. Otherwise the run stops right here. Once it fails correctly, the test is frozen.

**Screen:** the `edit_file` step and the diff.

> Then the agent fixes the source code. In this phase it cannot edit any test or any pytest configuration. The tool refuses.

## Chapter 6. The proof gate (7:30-9:00)

**Screen:** Proof gate table on the run page.

> This is the heart of RepoFix. Eight checks decide whether the fix is accepted, and none of them is the model's opinion.
>
> The frozen test is unchanged. No existing test or test config was changed. No suspicious code was added, in the fix or in the test, like network calls, environment reads or ways to skip a test. The change is inside the policy. The reproduction test now passes. Every test that passed before still passes. The whole suite runs three times, and all three runs agree. And with the fix removed, the reproduction test fails again, so the fix is what made the difference.
>
> If any check fails, there is no pull request.

## Chapter 7. The draft pull request (9:00-10:00)

**Screen:** GitHub, the new draft PR: author, body, Files changed.

> All checks passed, so RepoFix opened a draft pull request. It is made by the RepoFix GitHub App's bot, not by my account. The description has the summary, the root cause, every proof check and the files changed. It is a draft, so a person has to review it and merge it.

## Chapter 8. The review loop (10:00-11:30)

**Screen:** the PR → *Files changed* → *Review changes* → *Request changes* with: "Please explain the bundle rule in a comment."

> What if the reviewer wants a change? I click Request changes, just like with a human colleague.

**Screen:** dashboard, the new run of type `review 1`, then the PR: the new commit and the bot's reply.

> RepoFix runs one review round. It clones the pull request branch as it is now, including anything a person pushed. It measures the baseline at the original base commit. It makes the change, runs the whole proof gate again, and pushes one normal commit on top. It never force-pushes, so nobody's work is lost.
>
> After two rounds, by default, it stops and hands the pull request to a person. Only the owner, org members and collaborators can start a round.

## Chapter 9. Safety and prompt injection (11:30-12:45)

**Screen:** README → "Safety rules" and "Prompt-injection defense".

> Safety lives in code, not in the prompt. Issue text, review text and file contents are wrapped as untrusted data. But the real protection is that the model simply has no way to do damage. No shell, no network, no access to my files. Its edit tool refuses tests, CI config and the policy file. And the proof gate blocks suspicious code.

**Screen:** VS Code, `tests/test_injection.py`.

> To prove it, I test with an obedient fake model that does exactly what each injected instruction says. In every case the change is refused, or the run stops before anything is pushed.

## Chapter 10. The benchmark and honest results (12:45-14:00)

**Screen:** dashboard → Benchmark.

> To measure it, I built a benchmark over all 25 cases. Each case runs the full pipeline in Docker against a fake GitHub. Then the hidden tests score the code that RepoFix pushed.
>
> Here are the real numbers. *(Read the rows on screen exactly. Do not round up.)*
>
> With two small local models on a laptop CPU, Llama 3.1 8B and Qwen 2.5 Coder 7B, RepoFix fixed none of the 22 bugs. Those models could not write a test that shows the bug. But it also opened no wrong pull request. Every case came back to a person with a reason. That is the design working: when the model is weak, nothing bad reaches the client's repo.
>
> I also track false fixes. Those are fixes that pass RepoFix's own checks but fail the hidden tests. That number is shown, not hidden.

## Chapter 11. Code tour and tests (14:00-14:45)

**Screen:** VS Code: `repofix/pipeline.py`, `repofix/proof.py`, `repofix/tools.py`, `repofix/review.py`; then terminal `uv run pytest -q` result line.

> The code is plain Python: the pipeline, the proof gate, the tools and the review loop, each in its own file. There are 406 automated tests, and every rule I mentioned has a test that pins it.

## Chapter 12. Deploying for a client, and close (14:45-15:30)

**Screen:** `docs/client-pack/` folder: brief, install guide, runbook, results report.

> For a client deployment I wrote the pack an engineer would hand over: a brief with scope and success criteria, an install guide, a runbook that says what to do for each state, and a results report. The client here is fictional.
>
> That's RepoFix: an agent that proves its fixes, and stops when it can't. The code is on GitHub. Thanks for watching.

## After recording

- Close the PR the recording made without merging, and delete `repofix/issue-1` (it would remove bug B01 from the demo repo's `main`).
- Upload unlisted to YouTube or as a file on LinkedIn. Put the link at the top of the README.
