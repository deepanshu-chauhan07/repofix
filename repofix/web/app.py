"""Server-rendered dashboard: a runs table and a page per run."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from repofix.bench_report import CASE_COLUMNS, SUMMARY_COLUMNS, case_cells, load_results, summary_cells
from repofix.policy import Policy
from repofix.store import Store
from repofix.webhooks import route_event, verify_signature

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE.parents[1] / "results"
STREAM_SECONDS = 30 * 60

# The runs page summary: the states a person acts on, in the order a run reaches them.
SUMMARY_STATES = [("PR_OPEN", "PR open"), ("IN_REVIEW", "in review"), ("MERGED", "merged"),
                  ("NEEDS_HUMAN", "needs a person"), ("FAILED", "failed")]

STATE_KIND = {
    "PR_OPEN": "good", "VERIFIED": "good", "MERGED": "good",
    "IN_REVIEW": "neutral",
    "NEEDS_HUMAN": "warning",
    "FAILED": "critical",
}


def _duration(run: dict) -> str:
    if not run.get("finished_at"):
        return "running"
    secs = int((datetime.fromisoformat(run["finished_at"]) - datetime.fromisoformat(run["started_at"])).total_seconds())
    return f"{secs // 60}m {secs % 60:02d}s" if secs >= 60 else f"{secs}s"


def _diff_lines(diff: str | None) -> list[tuple[str, str]]:
    out = []
    for line in (diff or "").splitlines():
        if line.startswith(("+++", "---", "diff --git", "index ", "new file")):
            cls = "meta"
        elif line.startswith("@@"):
            cls = "hunk"
        elif line.startswith("+"):
            cls = "add"
        elif line.startswith("-"):
            cls = "del"
        else:
            cls = "ctx"
        out.append((cls, line))
    return out


def _policy_rows(p: dict) -> list[tuple[str, str]]:
    b = p.get("budget") or {}
    return [
        ("allowed_paths", ", ".join(p.get("allowed_paths") or []) or "whole repo"),
        ("blocked_paths", ", ".join(p.get("blocked_paths") or []) or "none"),
        ("max_files_changed", str(p.get("max_files_changed", ""))),
        ("test_command", str(p.get("test_command", ""))),
        ("budget", f"{b.get('max_steps', '?')} steps, {b.get('max_tokens', 0):,} tokens, {b.get('max_minutes', '?')} min"),
        ("review_rounds", str(p.get("review_rounds", ""))),
    ]


def _policy_view(policy_json: str | None) -> dict | None:
    """What the dashboard shows for a recorded policy: its source, and its settings or its error."""
    if not policy_json:
        return None
    try:
        rec = json.loads(policy_json)
    except ValueError:
        return {"source": "unreadable record", "error": "", "rows": []}
    if "policy" not in rec:
        return {"source": rec.get("source", ""), "error": rec.get("error", ""), "rows": []}
    return {"source": rec.get("source", ""), "error": None, "rows": _policy_rows(rec["policy"])}


def _sse(event: str) -> str:
    return f"event: {event}\ndata: {{}}\n\n"


def create_app(store: Store, webhook_secret: str | None = None, owner: str | None = None,
               results_dir: Path = RESULTS_DIR, stream_seconds: float = STREAM_SECONDS) -> FastAPI:
    """The dashboard; with a webhook secret, also POST /webhook (record, dedupe, enqueue; never runs work)."""
    app = FastAPI(title="RepoFix", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals.update(state_kind=lambda s: STATE_KIND.get(s, "neutral"), duration=_duration)

    def page(request: Request, name: str, nav: str, **ctx):
        return templates.TemplateResponse(request, name, {"nav": nav, **ctx})

    def run_context(run_id: int) -> dict:
        data = store.get_run(run_id)
        if data is None:
            raise HTTPException(404, "no such run")
        return {
            "run": data,
            "events": store.events(run_id),
            "steps": store.steps(run_id),
            "proof": json.loads(data["proof_json"]) if data.get("proof_json") else [],
            "diff": _diff_lines(data.get("diff")),
            "policy": _policy_view(data.get("policy_json")),
            "reviews": store.review_runs(run_id) if data.get("kind", "fix") == "fix" else [],
        }

    @app.get("/", response_class=HTMLResponse)
    def runs(request: Request, partial: int = 0, state: str = ""):
        rows = store.list_runs()
        shown = [r for r in rows if r["state"] == state] if state else rows
        if partial:
            return templates.TemplateResponse(request, "_runs_rows.html", {"runs": shown, "state": state})
        counts = [(s, label, sum(r["state"] == s for r in rows)) for s, label in SUMMARY_STATES]
        return page(request, "runs.html", "runs", runs=shown, state=state, total=len(rows), counts=counts)

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def run(request: Request, run_id: int):
        return page(request, "run.html", "runs", **run_context(run_id))

    @app.get("/runs/{run_id}/live", response_class=HTMLResponse)
    def run_live(request: Request, run_id: int):
        return templates.TemplateResponse(request, "_run_live.html", run_context(run_id))

    @app.get("/runs/{run_id}/stream")
    async def run_stream(run_id: int):
        if store.get_run(run_id) is None:
            raise HTTPException(404, "no such run")

        async def events():
            last, started = None, time.monotonic()
            while time.monotonic() - started < stream_seconds:
                data = store.get_run(run_id)
                sig = (data["state"], len(store.events(run_id)), len(store.steps(run_id)), len(data.get("log") or ""))
                if last is not None and sig != last:
                    yield _sse("changed")
                last = sig
                if data["finished_at"]:  # the agent's work is over; later states change rarely
                    yield _sse("done")
                    return
                await asyncio.sleep(1)
        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/stream")
    async def runs_stream():
        async def events():
            last, started = None, time.monotonic()
            while time.monotonic() - started < stream_seconds:
                rows = store.list_runs()
                sig = (rows[0]["id"] if rows else 0, tuple(r["state"] for r in rows))
                if last is not None and sig != last:
                    yield _sse("changed")
                last = sig
                await asyncio.sleep(min(1, stream_seconds))
        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/jobs", response_class=HTMLResponse)
    def jobs(request: Request):
        return page(request, "jobs.html", "jobs", jobs=store.jobs(), deliveries=store.deliveries())

    @app.get("/policy", response_class=HTMLResponse)
    def policy(request: Request):
        repos = [{"repo": r["repo"], "run_id": r["run_id"], "view": _policy_view(r["policy_json"])}
                 for r in store.latest_policies()]
        return page(request, "policy.html", "policy", repos=repos, has_runs=bool(store.list_runs()),
                    defaults=_policy_rows(Policy().model_dump()))

    @app.get("/benchmark", response_class=HTMLResponse)
    def benchmark(request: Request):
        results = load_results(Path(results_dir))
        models = [{"model": r["model"], "summary": summary_cells(r),
                   "cases": [(c["state"], case_cells(c)) for c in r["cases"]]} for r in results]
        return page(request, "benchmark.html", "benchmark", models=models,
                    summary_columns=SUMMARY_COLUMNS, case_columns=CASE_COLUMNS)

    if webhook_secret:
        @app.post("/webhook")
        async def webhook(request: Request):
            body = await request.body()
            if not verify_signature(webhook_secret, body, request.headers.get("x-hub-signature-256")):
                return JSONResponse({"error": "bad signature"}, status_code=401)
            try:
                payload = json.loads(body)
            except ValueError:
                return JSONResponse({"error": "body is not JSON"}, status_code=400)
            event = request.headers.get("x-github-event", "")
            delivery = request.headers.get("x-github-delivery", "")
            if not delivery:
                return JSONResponse({"error": "missing delivery id"}, status_code=400)
            if not store.record_delivery(delivery, event, hashlib.sha256(body).hexdigest()):
                return JSONResponse({"status": "duplicate"}, status_code=200)
            job = route_event(event, payload if isinstance(payload, dict) else {}, delivery, owner or "")
            if job is None:
                store.set_delivery_outcome(delivery, "ignored")
                return JSONResponse({"status": "ignored"}, status_code=202)
            job_id = store.enqueue(job)
            store.set_delivery_outcome(delivery, "queued")
            return JSONResponse({"status": "queued", "job": job_id}, status_code=202)

    return app
