"""GitHub webhook checks and routing. Only the owner's repos, only events sent by people, and only reviews
by the owner, org members or collaborators."""

from __future__ import annotations

import hashlib
import hmac
import json

from repofix.models import REVIEWER_ASSOCIATIONS, Job

TRIGGER_LABEL = "repofix"


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """Check X-Hub-Signature-256 (HMAC-SHA256 of the raw body) in constant time."""
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


def _from_person(payload: dict) -> bool:
    sender = payload.get("sender") or {}
    return sender.get("type") != "Bot" and not str(sender.get("login", "")).endswith("[bot]")


def route_event(event: str, payload: dict, delivery_id: str, owner: str) -> Job | None:
    """The job a webhook asks for, or None. Events from bots (RepoFix itself included) or from repos of
    another owner never start work."""
    repo = payload.get("repository") or {}
    if (repo.get("owner") or {}).get("login") != owner or not _from_person(payload):
        return None
    name = repo.get("full_name", "")
    action = payload.get("action")
    if event == "issues" and action == "labeled" and (payload.get("label") or {}).get("name") == TRIGGER_LABEL:
        return Job("fix", name, int(payload["issue"]["number"]), delivery_id)
    if event == "pull_request_review" and action == "submitted":
        review = payload.get("review") or {}
        if review.get("author_association") not in REVIEWER_ASSOCIATIONS:
            return None  # only the owner, org members and collaborators may drive RepoFix's review loop
        detail = json.dumps({"state": str(review.get("state", "")).lower(), "review_id": int(review.get("id") or 0),
                             "reviewer": str((payload.get("sender") or {}).get("login", ""))})
        return Job("review", name, int(payload["pull_request"]["number"]), delivery_id, detail)
    if event == "pull_request" and action == "closed" and (payload.get("pull_request") or {}).get("merged"):
        return Job("merged", name, int(payload["pull_request"]["number"]), delivery_id)
    return None
