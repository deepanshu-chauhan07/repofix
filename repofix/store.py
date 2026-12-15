"""SQLite record of every run: state transitions, agent steps, tokens and results."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from repofix.models import FINAL_STATES, Issue, Job, RunState

MAX_RESULT_CHARS = 4000

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo TEXT NOT NULL,
    issue_number INTEGER NOT NULL,
    issue_url TEXT NOT NULL,
    title TEXT NOT NULL,
    model TEXT NOT NULL,
    state TEXT NOT NULL,
    reason TEXT,
    base_sha TEXT,
    pr_url TEXT,
    diff TEXT,
    proof_json TEXT,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    ts TEXT NOT NULL,
    state TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    ts TEXT NOT NULL,
    phase TEXT NOT NULL,
    tool TEXT NOT NULL,
    args TEXT NOT NULL,
    result TEXT NOT NULL,
    tokens INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS deliveries (
    id TEXT PRIMARY KEY,
    event TEXT NOT NULL,
    received_at TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    repo TEXT NOT NULL,
    number INTEGER NOT NULL,
    delivery_id TEXT NOT NULL,
    state TEXT NOT NULL,
    run_id INTEGER,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    finished_at TEXT
);
"""

UPDATABLE = {
    "reason", "base_sha", "pr_url", "diff", "proof_json", "prompt_tokens", "completion_tokens", "finished_at",
    "policy_json",
}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        dcols = {r["name"] for r in self._db.execute("PRAGMA table_info(deliveries)")}
        if "body_sha" not in dcols:  # databases created before the replay fix
            self._db.execute("ALTER TABLE deliveries ADD COLUMN body_sha TEXT NOT NULL DEFAULT ''")
            self._db.commit()
        cols = {r["name"] for r in self._db.execute("PRAGMA table_info(runs)")}
        if "log" not in cols:  # databases created before M3
            self._db.execute("ALTER TABLE runs ADD COLUMN log TEXT NOT NULL DEFAULT ''")
            self._db.commit()
        for name, decl in (("policy_json", "TEXT"), ("kind", "TEXT NOT NULL DEFAULT 'fix'"),
                           ("parent_run_id", "INTEGER"), ("review_round", "INTEGER")):
            if name not in cols:  # databases created before M4
                self._db.execute(f"ALTER TABLE runs ADD COLUMN {name} {decl}")
                self._db.commit()
        # The webhook handler and the worker thread share this connection: one writer at a time.
        self._lock = threading.RLock()

    def create_run(self, issue: Issue, model: str, kind: str = "fix", parent_run_id: int | None = None,
                   review_round: int | None = None) -> int:
        with self._lock:
            now = _now()
            cur = self._db.execute(
                "INSERT INTO runs (repo, issue_number, issue_url, title, model, state, started_at, kind,"
                " parent_run_id, review_round) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (issue.repo, issue.number, issue.url, issue.title, model, RunState.RECEIVED, now, kind,
                 parent_run_id, review_round),
            )
            run_id = cur.lastrowid
            self._db.execute(
                "INSERT INTO events (run_id, ts, state, detail) VALUES (?, ?, ?, ?)",
                (run_id, now, RunState.RECEIVED, issue.url),
            )
            self._db.commit()
            return run_id

    def set_state(self, run_id: int, state: RunState, detail: str = "", final: bool = False) -> None:
        with self._lock:
            now = _now()
            self._db.execute("UPDATE runs SET state = ? WHERE id = ?", (str(state), run_id))
            if final or state in FINAL_STATES:
                self._db.execute(
                    "UPDATE runs SET finished_at = COALESCE(finished_at, ?), reason = ? WHERE id = ?",
                    (now, detail, run_id)
                )
            self._db.execute(
                "INSERT INTO events (run_id, ts, state, detail) VALUES (?, ?, ?, ?)",
                (run_id, now, str(state), detail),
            )
            self._db.commit()

    def update(self, run_id: int, **fields) -> None:
        with self._lock:
            unknown = set(fields) - UPDATABLE
            if unknown:
                raise ValueError(f"cannot update run fields: {sorted(unknown)}")
            if not fields:
                return
            cols = ", ".join(f"{k} = ?" for k in fields)
            self._db.execute(f"UPDATE runs SET {cols} WHERE id = ?", (*fields.values(), run_id))
            self._db.commit()

    def add_step(self, run_id: int, phase: str, tool: str, args: dict, result: str, tokens: int = 0) -> None:
        with self._lock:
            if len(result) > MAX_RESULT_CHARS:
                result = result[:MAX_RESULT_CHARS] + "\n[truncated]"
            self._db.execute(
                "INSERT INTO steps (run_id, ts, phase, tool, args, result, tokens) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, _now(), phase, tool, json.dumps(args, default=str), result, tokens),
            )
            self._db.commit()

    def append_log(self, run_id: int, line: str) -> None:
        """Add a timestamped line to the run's sandbox log."""
        with self._lock:
            self._db.execute("UPDATE runs SET log = log || ? WHERE id = ?", (f"{_now()[11:19]} {line}\n", run_id))
            self._db.commit()

    def unfinished_runs(self) -> list[int]:
        return [r["id"] for r in self._db.execute("SELECT id FROM runs WHERE finished_at IS NULL")]

    def get_run(self, run_id: int) -> dict | None:
        row = self._db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def list_runs(self) -> list[dict]:
        return [dict(r) for r in self._db.execute("SELECT * FROM runs ORDER BY id DESC")]

    def events(self, run_id: int) -> list[dict]:
        rows = self._db.execute("SELECT * FROM events WHERE run_id = ? ORDER BY id", (run_id,))
        return [dict(r) for r in rows]

    def steps(self, run_id: int) -> list[dict]:
        rows = self._db.execute("SELECT * FROM steps WHERE run_id = ? ORDER BY id", (run_id,))
        out = []
        for r in rows:
            d = dict(r)
            d["args"] = json.loads(d["args"])
            out.append(d)
        return out

    # --- webhook deliveries and jobs ---

    def record_delivery(self, delivery_id: str, event: str, body_sha: str = "") -> bool:
        """Record a webhook delivery; False when its id or its exact body was seen before. GitHub reuses the
        id for a redelivery; a replay of a copied body under a new id (the id is not signed) is caught by
        the body hash, since two genuine events never have identical bodies."""
        with self._lock:
            seen = self._db.execute(
                "SELECT 1 FROM deliveries WHERE id = ? OR (? != '' AND body_sha = ?)",
                (delivery_id, body_sha, body_sha)).fetchone()
            if seen:
                return False
            self._db.execute("INSERT INTO deliveries (id, event, received_at, body_sha) VALUES (?, ?, ?, ?)",
                             (delivery_id, event, _now(), body_sha))
            self._db.commit()
            return True

    def set_delivery_outcome(self, delivery_id: str, outcome: str) -> None:
        with self._lock:
            self._db.execute("UPDATE deliveries SET outcome = ? WHERE id = ?", (outcome, delivery_id))
            self._db.commit()

    def enqueue(self, job: Job) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO jobs (kind, repo, number, delivery_id, state, detail, created_at)"
                " VALUES (?, ?, ?, ?, 'queued', ?, ?)",
                (job.kind, job.repo, job.number, job.delivery_id, job.detail, _now()))
            self._db.commit()
            return cur.lastrowid

    def claim_next_job(self) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM jobs WHERE state = 'queued' ORDER BY id LIMIT 1").fetchone()
            if row is None:
                return None
            self._db.execute("UPDATE jobs SET state = 'running' WHERE id = ?", (row["id"],))
            self._db.commit()
            return {**dict(row), "state": "running"}

    def finish_job(self, job_id: int, state: str, detail: str = "", run_id: int | None = None) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE jobs SET state = ?, detail = ?, run_id = COALESCE(?, run_id), finished_at = ? WHERE id = ?",
                (state, detail, run_id, _now(), job_id))
            self._db.commit()

    def jobs(self, limit: int = 100) -> list[dict]:
        return [dict(r) for r in self._db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,))]

    def deliveries(self, limit: int = 100) -> list[dict]:
        return [dict(r) for r in self._db.execute(
            "SELECT * FROM deliveries ORDER BY received_at DESC, rowid DESC LIMIT ?", (limit,))]

    def active_run(self, repo: str, number: int, since: str | None = None) -> int | None:
        """Newest run for this issue that is still working, or (with `since`) that was still working at or
        after that time: a run that covered an event already answers it."""
        row = self._db.execute(
            "SELECT id FROM runs WHERE repo = ? AND issue_number = ?"
            " AND (finished_at IS NULL OR (? IS NOT NULL AND finished_at >= ?))"
            " ORDER BY id DESC LIMIT 1", (repo, number, since, since)).fetchone()
        return row["id"] if row else None

    def latest_policies(self) -> list[dict]:
        """Per repo, the policy recorded by its newest run that got as far as loading one."""
        rows = self._db.execute(
            "SELECT repo, id AS run_id, policy_json FROM runs r WHERE policy_json IS NOT NULL AND id ="
            " (SELECT MAX(id) FROM runs WHERE repo = r.repo AND policy_json IS NOT NULL) ORDER BY repo")
        return [dict(r) for r in rows]

    def review_runs(self, parent_run_id: int) -> list[dict]:
        rows = self._db.execute("SELECT * FROM runs WHERE parent_run_id = ? ORDER BY id", (parent_run_id,))
        return [dict(r) for r in rows]

    def run_for_pr(self, repo: str, pr_number: int) -> int | None:
        row = self._db.execute(
            "SELECT id FROM runs WHERE repo = ? AND pr_url LIKE ? AND kind = 'fix' ORDER BY id DESC LIMIT 1",
            (repo, f"%/pull/{pr_number}")).fetchone()
        return row["id"] if row else None
