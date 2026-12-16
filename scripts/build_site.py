"""Build a read-only, static copy of the dashboard for GitHub Pages.

Renders every dashboard page with the real app and templates, from:
  data/repofix.db  live GitHub App runs on repofix-demo (kept as runs 1, 2, ...)
  data/bench.db    benchmark runs, GitHub simulated (renumbered from 101)
  results/*.json   the Benchmark page

The copy has no server: nothing on it can start a run, and it holds no keys.
Usage: uv run python scripts/build_site.py [OUT_DIR] [--base /repofix]
"""
from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import tempfile
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from repofix.store import Store
from repofix.web.app import HERE, create_app

ROOT = Path(__file__).resolve().parents[1]
BENCH_OFFSET = 100

# Anything that must never reach a public page. The build stops if one is found.
FORBIDDEN = [r"/home/", r"gsk_[A-Za-z0-9]", r"gh[pousr]_[A-Za-z0-9]{10}", r"smee\.io", r"BEGIN [A-Z ]*PRIVATE KEY",
             r"@gmail\.com"]
# More patterns (one per line) can live in .site-forbidden, which is git-ignored, so private names never enter the repo.
_LOCAL = ROOT / ".site-forbidden"
if _LOCAL.exists():
    FORBIDDEN += [re.escape(w.strip()) for w in _LOCAL.read_text().splitlines() if w.strip()]


def merged_db(dst: Path) -> None:
    shutil.copy(ROOT / "data/repofix.db", dst)
    bench = ROOT / "data/bench.db"
    if not bench.exists():
        return
    con = sqlite3.connect(dst)
    con.execute("ATTACH ? AS b", (str(bench),))
    cols = [r[1] for r in con.execute("PRAGMA b.table_info(runs)")]
    sel = ", ".join(f"{c} + {BENCH_OFFSET}" if c == "id" else
                    f"CASE WHEN {c} IS NULL THEN NULL ELSE {c} + {BENCH_OFFSET} END" if c == "parent_run_id" else c
                    for c in cols)
    con.execute(f"INSERT INTO runs ({', '.join(cols)}) SELECT {sel} FROM b.runs")
    for table in ("events", "steps"):
        tcols = [r[1] for r in con.execute(f"PRAGMA b.table_info({table})") if r[1] != "id"]
        tsel = ", ".join(f"run_id + {BENCH_OFFSET}" if c == "run_id" else c for c in tcols)
        con.execute(f"INSERT INTO {table} ({', '.join(tcols)}) SELECT {tsel} FROM b.{table}")
    con.commit()
    con.close()


def static_links(html: str, base: str) -> str:
    html = html.replace(str(ROOT) + "/", "")  # error messages show paths relative to the repo
    html = re.sub(r'<script src="/static/live\.js"[^>]*></script>', "", html)
    html = re.sub(r'href="/\?state=([A-Z_]+)"', lambda m: f'href="{base}/state-{m.group(1)}.html"', html)
    html = re.sub(r'href="/runs/(\d+)"', lambda m: f'href="{base}/runs/{m.group(1)}.html"', html)
    html = re.sub(r'href="/(jobs|policy|benchmark)"', lambda m: f'href="{base}/{m.group(1)}.html"', html)
    html = html.replace('href="/static/', f'href="{base}/static/').replace('href="/"', f'href="{base}/"')
    html = re.sub(r'<a([^>]*) href="fake-github://[^"]*"', r"<a\1", html)  # benchmark PRs were never on GitHub
    html = html.replace('<td class="num mono">running</td>', '<td class="num mono">unfinished</td>')  # a snapshot runs nothing
    banner = (f'<div class="snapshot">Read-only snapshot of the RepoFix dashboard, built {date.today().isoformat()} '
              f'from real runs. Runs 1–{BENCH_OFFSET - 1}: live GitHub App runs on repofix-demo. '
              f'Runs {BENCH_OFFSET + 1}+: benchmark runs, where GitHub is simulated. Nothing here can start a run. '
              f'<a href="https://github.com/deepanshu-chauhan07/repofix">Source on GitHub</a>.</div>')
    return html.replace("<main>", banner + "<main>", 1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=str(ROOT / "site"))
    ap.add_argument("--base", default="/repofix")
    args = ap.parse_args()
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    (out / "runs").mkdir(parents=True)
    shutil.copytree(HERE / "static", out / "static", ignore=shutil.ignore_patterns("live.js"))
    with open(out / "static/style.css", "a") as f:
        f.write("\n.snapshot{margin:0;padding:10px 24px;background:#FFF8E6;border-bottom:1px solid #EADDB8;"
                "font-size:14px;color:#5A4A1E}\n.snapshot a{color:inherit;text-decoration:underline}\n")

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "site.db"
        merged_db(db)
        store = Store(db)
        client = TestClient(create_app(store))
        pages = {"index.html": "/", "jobs.html": "/jobs", "policy.html": "/policy", "benchmark.html": "/benchmark"}
        runs = store.list_runs()
        for state in sorted({r["state"] for r in runs}):
            pages[f"state-{state}.html"] = f"/?state={state}"
        for r in runs:
            pages[f"runs/{r['id']}.html"] = f"/runs/{r['id']}"
        for name, url in pages.items():
            resp = client.get(url)
            resp.raise_for_status()
            (out / name).write_text(static_links(resp.text, args.base.rstrip("/")))

    found = [(p.relative_to(out), pat) for p in out.rglob("*") if p.is_file()
             for pat in FORBIDDEN if re.search(pat, p.read_text(errors="ignore"), re.I)]
    if found:
        shutil.rmtree(out)
        raise SystemExit(f"stopped: private text found in {found[:5]}")
    (out / ".nojekyll").write_text("")
    print(f"{len(pages)} pages, {len(runs)} runs -> {out}")


if __name__ == "__main__":
    main()
