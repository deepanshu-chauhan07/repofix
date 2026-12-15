import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from repofix.models import Job
from repofix.store import Store
from repofix.web.app import create_app
from repofix.webhooks import route_event, verify_signature

SECRET = "whsec_test"
OWNER = "deepanshu-chauhan07"
REPO = f"{OWNER}/repofix-demo"


def _sig(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _labeled(label="repofix", sender="deepanshu-chauhan07", sender_type="User", owner=OWNER, number=1):
    return {
        "action": "labeled",
        "label": {"name": label},
        "issue": {"number": number, "title": "Discount applied twice"},
        "repository": {"full_name": f"{owner}/repofix-demo", "owner": {"login": owner}},
        "sender": {"login": sender, "type": sender_type},
    }


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "r.db")


@pytest.fixture
def client(store):
    return TestClient(create_app(store, webhook_secret=SECRET, owner=OWNER))


def _post(client, payload, event="issues", delivery="d-1", sig=None):
    body = json.dumps(payload).encode()
    headers = {"X-GitHub-Event": event, "X-GitHub-Delivery": delivery, "Content-Type": "application/json",
               "X-Hub-Signature-256": sig if sig is not None else _sig(body)}
    return client.post("/webhook", content=body, headers=headers)


def test_signature_valid_and_invalid():
    body = b'{"a":1}'
    assert verify_signature(SECRET, body, _sig(body))
    assert not verify_signature(SECRET, body, _sig(body, "other"))
    assert not verify_signature(SECRET, body, None)
    assert not verify_signature(SECRET, body, "sha1=" + hashlib.sha1(body).hexdigest())
    assert not verify_signature(SECRET, body + b" ", _sig(body))


def test_webhook_rejects_bad_signature(client, store):
    resp = _post(client, _labeled(), sig="sha256=" + "0" * 64)
    assert resp.status_code == 401
    assert store.deliveries() == [] and store.jobs() == []


def test_label_event_enqueues_fix_job(client, store):
    resp = _post(client, _labeled())
    assert resp.status_code == 202 and resp.json()["status"] == "queued"
    [job] = store.jobs()
    assert (job["kind"], job["repo"], job["number"], job["state"]) == ("fix", REPO, 1, "queued")
    assert store.deliveries()[0]["outcome"] == "queued"


def test_duplicate_delivery_enqueues_once(client, store):
    assert _post(client, _labeled(), delivery="same").status_code == 202
    again = _post(client, _labeled(), delivery="same")
    assert again.status_code == 200 and again.json()["status"] == "duplicate"
    assert len(store.jobs()) == 1


@pytest.mark.parametrize("payload", [
    _labeled(sender="repofix-deepanshu[bot]"),
    _labeled(sender="ci-helper", sender_type="Bot"),
    _labeled(owner="someone-else"),
])
def test_bot_and_foreign_events_are_ignored(client, store, payload):
    resp = _post(client, payload)
    assert resp.status_code == 202 and resp.json()["status"] == "ignored"
    assert store.jobs() == []


def test_other_label_ignored(client, store):
    assert _post(client, _labeled(label="bug")).json()["status"] == "ignored"
    assert store.jobs() == []


def test_review_and_merge_events_route():
    repo = {"full_name": REPO, "owner": {"login": OWNER}}
    sender = {"login": OWNER, "type": "User"}
    review = {"action": "submitted", "pull_request": {"number": 26}, "repository": repo, "sender": sender,
              "review": {"id": 5, "state": "changes_requested", "author_association": "OWNER"}}
    merged = {"action": "closed", "pull_request": {"number": 26, "merged": True}, "repository": repo,
              "sender": sender}
    closed = {"action": "closed", "pull_request": {"number": 26, "merged": False}, "repository": repo,
              "sender": sender}
    assert route_event("pull_request_review", review, "d1", OWNER) == Job(
        "review", REPO, 26, "d1", json.dumps({"state": "changes_requested", "review_id": 5, "reviewer": OWNER}))
    assert route_event("pull_request", merged, "d2", OWNER) == Job("merged", REPO, 26, "d2")
    assert route_event("pull_request", closed, "d3", OWNER) is None
    assert route_event("issues", _labeled(), "d4", OWNER) == Job("fix", REPO, 1, "d4")
    assert route_event("ping", {"zen": "x"}, "d5", OWNER) is None


def test_bad_json_with_valid_signature_is_rejected(client, store):
    body = b"not json"
    resp = client.post("/webhook", content=body, headers={
        "X-GitHub-Event": "issues", "X-GitHub-Delivery": "d-x", "X-Hub-Signature-256": _sig(body)})
    assert resp.status_code == 400 and store.jobs() == []


def test_no_webhook_route_without_secret(store):
    resp = TestClient(create_app(store)).post("/webhook", content=b"{}")
    assert resp.status_code in (404, 405)


def test_store_job_queue(store):
    a = store.enqueue(Job("fix", REPO, 1, "d1"))
    b = store.enqueue(Job("fix", REPO, 2, "d2"))
    first = store.claim_next_job()
    assert first["id"] == a and first["state"] == "running"
    assert store.claim_next_job()["id"] == b
    assert store.claim_next_job() is None
    store.finish_job(a, "done", "ok", run_id=5)
    job = next(j for j in store.jobs() if j["id"] == a)
    assert (job["state"], job["detail"], job["run_id"]) == ("done", "ok", 5) and job["finished_at"]


def test_replayed_body_with_new_delivery_id_is_duplicate(client, store):
    # review I3: the delivery id is not signed; a copied body+signature under a new id must not start work
    assert _post(client, _labeled(), delivery="orig").status_code == 202
    replay = _post(client, _labeled(), delivery="forged-new-id")
    assert replay.status_code == 200 and replay.json()["status"] == "duplicate"
    assert len(store.jobs()) == 1


def _review_payload(association, state="changes_requested", review_id=5, login="alice"):
    return {"action": "submitted", "pull_request": {"number": 26},
            "repository": {"full_name": REPO, "owner": {"login": OWNER}},
            "sender": {"login": login, "type": "User"},
            "review": {"id": review_id, "state": state, "author_association": association}}


def test_review_from_non_collaborator_is_ignored():
    for assoc in ["CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "NONE", None]:
        assert route_event("pull_request_review", _review_payload(assoc), "d", OWNER) is None


def test_review_job_detail_is_json():
    job = route_event("pull_request_review", _review_payload("COLLABORATOR", "CHANGES_REQUESTED"), "d", OWNER)
    assert job.kind == "review" and json.loads(job.detail) == {
        "state": "changes_requested", "review_id": 5, "reviewer": "alice"}
    assert route_event("pull_request_review", _review_payload("MEMBER", "approved"), "d", OWNER).kind == "review"
