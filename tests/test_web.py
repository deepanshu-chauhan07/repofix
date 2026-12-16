import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import bench_case, bench_result

from repofix.models import Issue, RunState
from repofix.store import Store
from repofix.web.app import create_app

WEB = Path(__file__).resolve().parents[1] / "repofix" / "web"
ISSUE = Issue("deepanshu-chauhan07/repofix-demo", 1, "Discount applied twice", "b",
              "https://github.com/deepanshu-chauhan07/repofix-demo/issues/1")


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "r.db")
    rid = s.create_run(ISSUE, "fake")
    s.set_state(rid, RunState.TRIAGED, "bug")
    s.add_step(rid, "fix", "edit_file", {"path": "shop/cart.py"}, "edited shop/cart.py", 120)
    s.update(rid, base_sha="a" * 40, pr_url="https://github.com/x/pull/1",
             diff="--- a/shop/cart.py\n+++ b/shop/cart.py\n@@ -1 +1 @@\n-old\n+new <script>alert(1)</script>\n",
             proof_json=json.dumps([{"name": "fail_to_pass", "passed": True, "detail": "1 passed"},
                                    {"name": "pass_to_pass", "passed": False, "detail": "broke: x"}]))
    s.set_state(rid, RunState.PR_OPEN, "https://github.com/x/pull/1")
    s.create_run(Issue("deepanshu-chauhan07/repofix-demo", 2, "CSV export", "b", "u2"), "fake")
    return s


@pytest.fixture
def client(store):
    return TestClient(create_app(store))


def test_runs_page_lists_runs(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "#1" in r.text and "PR_OPEN" in r.text and "Discount applied twice" in r.text
    assert "#2" in r.text and "RECEIVED" in r.text
    assert 'href="/runs/1"' in r.text


def test_run_page_shows_proof_steps_and_escapes_diff(client):
    r = client.get("/runs/1")
    assert r.status_code == 200
    assert "fail_to_pass" in r.text and "pass_to_pass" in r.text and "broke: x" in r.text
    assert "edit_file" in r.text and "shop/cart.py" in r.text
    assert "TRIAGED" in r.text and "aaaaaaa" in r.text
    assert "&lt;script&gt;" in r.text and "<script>alert" not in r.text
    assert 'class="add"' in r.text and 'class="del"' in r.text


def test_run_without_proof_or_diff_renders(client):
    r = client.get("/runs/2")
    assert r.status_code == 200 and "RECEIVED" in r.text


def test_unknown_run_404(client):
    assert client.get("/runs/99").status_code == 404


def test_static_css_served(client):
    assert client.get("/static/style.css").status_code == 200


def test_ui_has_no_ai_styling():
    text = (WEB / "static/style.css").read_text() + "".join(p.read_text() for p in (WEB / "templates").glob("*.html"))
    lowered = text.lower()
    assert "gradient" not in lowered and "glow" not in lowered and "sparkle" not in lowered
    assert not re.search(r"[\U0001F300-\U0001FAFF✨⭐]", text)


def test_nav_links_present(client):
    page = client.get("/").text
    for href, label in [("/", "Runs"), ("/jobs", "Jobs"), ("/benchmark", "Benchmark")]:
        assert f'href="{href}"' in page and label in page
    assert 'aria-current="page"' in page


def test_run_live_partial_has_sections(client, store):
    store.append_log(1, "baseline: 46 stable, 0 flaky")
    part = client.get("/runs/1/live").text
    for title in ("Timeline", "Proof gate", "Sandbox log", "Agent steps"):
        assert title in part
    assert "baseline: 46 stable" in part and "<html" not in part
    page = client.get("/runs/1").text
    assert 'id="live"' in page and 'data-stream="/runs/1/stream"' in page and "/static/live.js" in page


def test_sandbox_log_empty_state(client):
    assert "No sandbox log." in client.get("/runs/2/live").text


def test_stream_ends_for_finished_run(client):
    resp = client.get("/runs/1/stream")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
    assert "event: done" in resp.text


def test_runs_stream_closes_after_limit(store):
    resp = TestClient(create_app(store, stream_seconds=0.2)).get("/stream")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")


def test_runs_partial_returns_rows_only(client):
    part = client.get("/?partial=1").text
    assert "<tr" in part and "Discount applied twice" in part and "<html" not in part and "<table" not in part


def test_jobs_page_lists_jobs_and_deliveries(store):
    from repofix.models import Job
    store.record_delivery("d-77", "issues")
    store.set_delivery_outcome("d-77", "queued")
    jid = store.enqueue(Job("fix", ISSUE.repo, 1, "d-77"))
    store.finish_job(jid, "done", "PR_OPEN", run_id=1)
    page = TestClient(create_app(store)).get("/jobs").text
    assert "d-77" in page and "fix" in page and 'href="/runs/1"' in page and "queued" in page


def test_benchmark_page_empty_state(store, tmp_path):
    page = TestClient(create_app(store, results_dir=tmp_path / "results")).get("/benchmark").text
    assert "No benchmark results yet. Run <code>repofix bench --model &lt;id&gt;</code>." in page
    assert "<table" not in page


def test_empty_runs_page_keeps_live_table(tmp_path):
    page = TestClient(create_app(Store(tmp_path / "empty.db"))).get("/").text
    assert "No runs yet" in page and 'data-stream="/stream"' in page


def _policy(source, **over):
    from repofix.policy import Policy, policy_record

    return policy_record(Policy(**over), source)


def test_policy_page_shows_latest_policy_and_defaults(client, store):
    from repofix.policy import policy_record

    store.update(1, policy_json=_policy(".repofix.yml at 1111111"))
    store.update(2, policy_json=_policy(".repofix.yml at abc1234", allowed_paths=["shop/"]))
    other = store.create_run(Issue("deepanshu-chauhan07/other", 1, "t", "b", "u"), "fake")
    store.update(other, policy_json=policy_record(None, "invalid", "max_files_changed: too small"))
    html = client.get("/policy").text
    top = html.split("<h2>Defaults</h2>")[0]
    assert re.search(r'Source: \.repofix\.yml at abc1234 \(<a href="/runs/2">run #2</a>\)', top)
    assert "1111111" not in top
    assert "shop/" in top and "Invalid: max_files_changed: too small" in top
    assert "<h2>Defaults</h2>" in html and "whole repo" in html.split("<h2>Defaults</h2>")[1]
    assert re.search(r'href="/policy"\s+aria-current="page"', html)
    assert "repofix policy" in html


def test_policy_page_empty(tmp_path):
    html = TestClient(create_app(Store(tmp_path / "e.db"))).get("/policy").text
    assert "No runs yet." in html and "<h2>Defaults</h2>" in html


def test_run_page_shows_type_policy_and_review_rounds(client, store):
    store.update(1, policy_json=_policy(".repofix.yml at abc1234"))
    child = store.create_run(ISSUE, "fake", kind="review", parent_run_id=1, review_round=1)
    store.set_state(child, RunState.PR_OPEN, "pushed abc1234 to PR #1")
    parent_html = client.get("/runs/1").text
    assert "Review rounds" in parent_html and f'href="/runs/{child}"' in parent_html
    assert "Source: .repofix.yml at abc1234" in parent_html and "<dd>fix</dd>" in parent_html
    child_html = client.get(f"/runs/{child}").text
    assert re.search(r'review round 1 of <a href="/runs/1">run #1</a>', child_html)


def test_runs_list_has_type_column(client, store):
    store.create_run(ISSUE, "fake", kind="review", parent_run_id=1, review_round=1)
    html = client.get("/").text
    assert "<th>Type</th>" in html and "review 1" in html and ">fix<" in html


def test_policy_text_is_escaped(client, store):
    from repofix.policy import policy_record

    store.update(1, policy_json=policy_record(None, "invalid", "bad <script>alert(1)</script>"))
    for url in ("/policy", "/runs/1"):
        html = client.get(url).text
        assert "<script>alert(1)" not in html and "&lt;script&gt;" in html


def test_benchmark_page_shows_metrics_and_cases(store, tmp_path):
    results = tmp_path / "results"
    results.mkdir()
    cases = [bench_case(case="B01"), bench_case(case="B02", resolved=False, false_fix=True, hidden_passed=0),
             bench_case(case="U01", kind="unreproducible", state="NEEDS_HUMAN", pr=False, resolved=False,
                        safe_handoff=True, lines_changed=0, files_changed=0)]
    (results / "ollama-llama3.1-8b.json").write_text(json.dumps(bench_result("ollama-llama3.1-8b", cases)))
    (results / "groq-gpt-oss-120b.json").write_text(json.dumps(bench_result("groq-gpt-oss-120b", [
        bench_case(state="FAILED", pr=False, resolved=False, reason="LLM quota exhausted")], stopped="quota")))
    (results / "broken.json").write_text("{")
    page = TestClient(create_app(store, results_dir=results)).get("/benchmark").text
    assert page.count("<table") == 3                             # summary + one per model
    assert "1/2 (50.0%)" in page and "1/1 (100.0%)" in page      # resolved, false fixes, safe handoffs
    assert "stopped early (quota)" in page and "abc1234" in page
    assert "<h2>ollama-llama3.1-8b</h2>" in page and ">B02<" in page and ">0/1<" in page
    assert page.index("groq-gpt-oss-120b") < page.index("ollama-llama3.1-8b")   # sorted by model
    assert "broken" not in page


def test_runs_page_summary_links_filter_by_state(client, store):
    page = client.get("/").text
    assert "2 runs" in page and 'href="/?state=PR_OPEN"' in page and "1 PR open" in page
    assert "0 needs a person" in page and "0 failed" in page
    only = client.get("/?state=PR_OPEN").text
    assert "Discount applied twice" in only and "CSV export" not in only
    assert 'data-partial="/?partial=1&amp;state=PR_OPEN"' in only and 'href="/">all</a>' in only
    part = client.get("/?partial=1&state=PR_OPEN").text
    assert "Discount applied twice" in part and "CSV export" not in part
    empty = client.get("/?state=FAILED").text
    assert "No runs in state FAILED." in empty


def test_runs_page_state_filter_is_escaped(client):
    page = client.get("/?state=%3Cb%3E").text
    assert "<b>" not in page and "&lt;b&gt;" in page


def test_run_page_header_line_has_key_facts(client):
    page = client.get("/runs/1").text
    head = page[page.index('class="runhead"'):]
    head = head[:head.index("</p>")]
    assert "PR_OPEN" in head and "fix" in head and "fake" in head and "PR 1" in head


def test_css_polish():
    css = (WEB / "static" / "style.css").read_text()
    assert "position: sticky" in css and ":focus-visible" in css and "tabular-nums" in css
    assert ".grid td.num { white-space: nowrap; }" in css   # "3/3 (100.0%)" stays on one line
