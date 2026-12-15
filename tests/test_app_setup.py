import html
import json
import re
import stat

import httpx
import pytest
from fastapi.testclient import TestClient

from repofix.app_setup import build_manifest, create_setup_app, save_app_credentials

OWNER = "deepanshu-chauhan07"
SMEE = "https://smee.io/abc123"
PEM = "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----\n"


def _conversion(owner=OWNER):
    return {"id": 7, "slug": "repofix-x", "pem": PEM, "webhook_secret": "whsec_1", "owner": {"login": owner},
            "html_url": "https://github.com/apps/repofix-x"}


def test_manifest_permissions_and_events():
    m = build_manifest(OWNER, SMEE, "http://127.0.0.1:8765/callback")
    assert m["name"] == f"RepoFix {OWNER}" and m["public"] is False
    assert m["hook_attributes"] == {"url": SMEE, "active": True}
    assert m["redirect_url"] == "http://127.0.0.1:8765/callback"
    assert m["default_permissions"] == {"issues": "write", "pull_requests": "write", "contents": "write",
                                        "metadata": "read"}
    assert m["default_events"] == ["issues", "pull_request", "pull_request_review"]


def test_save_credentials_files_and_modes(tmp_path):
    app_dir = tmp_path / "cfg"
    env = save_app_credentials(_conversion(), SMEE, app_dir)
    key = app_dir / "app-key.pem"
    assert env == app_dir / "app.env"
    for f in (env, key):
        assert stat.S_IMODE(f.stat().st_mode) == 0o600
    text = env.read_text()
    assert "REPOFIX_APP_ID=7" in text and "REPOFIX_APP_SLUG=repofix-x" in text
    assert f"REPOFIX_SMEE_URL={SMEE}" in text and "REPOFIX_WEBHOOK_SECRET=whsec_1" in text
    assert f"REPOFIX_APP_KEY_FILE={key}" in text
    assert key.read_text() == PEM


def test_save_refuses_other_owner(tmp_path):
    app_dir = tmp_path / "cfg"
    with pytest.raises(ValueError):
        save_app_credentials(_conversion("someone-else"), SMEE, app_dir)
    assert not app_dir.exists() or not any(app_dir.iterdir())


def _client(tmp_path, calls, done):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(201, json=_conversion())
    app = create_setup_app(OWNER, SMEE, 8765, done.append, transport=httpx.MockTransport(handler),
                           app_dir=tmp_path / "cfg")
    return TestClient(app)


def _state(page: str) -> str:
    return re.search(r"state=([A-Za-z0-9_-]+)", page).group(1)


def test_setup_page_contains_manifest(tmp_path):
    page = _client(tmp_path, [], []).get("/").text
    assert 'action="https://github.com/settings/apps/new?state=' in page
    manifest = json.loads(html.unescape(re.search(r'name="manifest" value="([^"]*)"', page).group(1)))
    assert manifest["hook_attributes"]["url"] == SMEE


def test_callback_rejects_wrong_state(tmp_path):
    calls = []
    client = _client(tmp_path, calls, [])
    client.get("/")
    resp = client.get("/callback", params={"code": "c1", "state": "wrong"})
    assert resp.status_code == 400 and calls == []


def test_callback_saves_credentials(tmp_path):
    calls, done = [], []
    client = _client(tmp_path, calls, done)
    state = _state(client.get("/").text)
    resp = client.get("/callback", params={"code": "c1", "state": state})
    assert resp.status_code == 200 and calls == ["/app-manifests/c1/conversions"]
    assert done == [tmp_path / "cfg" / "app.env"]
    assert "repofix-demo" in resp.text and "whsec_1" not in resp.text and "PRIVATE KEY" not in resp.text
