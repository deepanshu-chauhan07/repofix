import json

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from repofix.app_auth import AppAuth, AppAuthError, AppConfig, AppConfigError, app_jwt, load_app_config

OWNER = "deepanshu-chauhan07"
REPO = f"{OWNER}/repofix-demo"
NOW = 1_800_000_000


@pytest.fixture(scope="module")
def keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return pem, key.public_key()


@pytest.fixture
def config(keypair):
    return AppConfig(app_id=123, slug="repofix-deepanshu", private_key=keypair[0], webhook_secret="s",
                     smee_url="https://smee.io/abc", model="fake")


def _auth(config, handler):
    return AppAuth(config, transport=httpx.MockTransport(handler), clock=lambda: NOW)


def _github(installation_account=OWNER, app_owner=OWNER, calls=None, fail=False):
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append((request.method, request.url.path, request.headers.get("authorization", "")))
        if fail:
            return httpx.Response(500, json={"message": "boom"})
        path = request.url.path
        if path == f"/repos/{REPO}/installation":
            return httpx.Response(200, json={"id": 99, "account": {"login": installation_account}})
        if path == "/app/installations/99/access_tokens" and request.method == "POST":
            return httpx.Response(201, json={"token": "ghs_test", "expires_at": "2027-01-01T00:00:00Z"})
        if path == "/app":
            return httpx.Response(200, json={"slug": "repofix-deepanshu", "owner": {"login": app_owner}})
        if path == "/users/repofix-deepanshu[bot]":
            return httpx.Response(200, json={"id": 42, "login": "repofix-deepanshu[bot]"})
        return httpx.Response(404, json={"message": "not found"})
    return handler


def test_jwt_claims_and_signature(keypair):
    token = app_jwt(123, keypair[0], NOW)
    claims = jwt.decode(token, keypair[1], algorithms=["RS256"], options={"verify_exp": False, "verify_iat": False})
    assert claims["iss"] == "123"
    assert claims["iat"] == NOW - 60 and claims["exp"] - claims["iat"] == 600


def test_installation_token_for_owner_repo(config):
    calls = []
    assert _auth(config, _github(calls=calls)).installation_token(REPO) == "ghs_test"
    post = [c for c in calls if c[0] == "POST"]
    assert post and post[0][2].startswith("Bearer ") and "ghs_" not in post[0][2]


def test_installation_on_other_account_refused(config):
    calls = []
    with pytest.raises(AppAuthError):
        _auth(config, _github(installation_account="someone-else", calls=calls)).installation_token(REPO)
    assert not any(path.endswith("/access_tokens") for _, path, _ in calls)


def test_repo_of_other_owner_refused(config):
    calls = []
    with pytest.raises(AppAuthError):
        _auth(config, _github(calls=calls)).installation_token("other/repo")
    assert calls == []


def test_check_app_owner(config):
    _auth(config, _github()).check_app()
    with pytest.raises(AppAuthError):
        _auth(config, _github(app_owner="someone-else")).check_app()


def test_bot_identity(config):
    assert _auth(config, _github()).bot_identity() == (
        "repofix-deepanshu[bot]", "42+repofix-deepanshu[bot]@users.noreply.github.com")


def test_errors_never_contain_secrets(config):
    auth = _auth(config, _github(fail=True))
    with pytest.raises(AppAuthError) as err:
        auth.installation_token(REPO)
    text = str(err.value)
    assert app_jwt(123, config.private_key, NOW) not in text and "ghs_" not in text and "PRIVATE KEY" not in text


def _write_env(tmp_path, pem, **override):
    key = tmp_path / "app-key.pem"
    key.write_text(pem)
    values = {"REPOFIX_APP_ID": "123", "REPOFIX_APP_SLUG": "repofix-deepanshu", "REPOFIX_APP_KEY_FILE": str(key),
              "REPOFIX_WEBHOOK_SECRET": "whsec", "REPOFIX_SMEE_URL": "https://smee.io/abc"}
    values.update(override)
    env = tmp_path / "app.env"
    env.write_text("".join(f"{k}={v}\n" for k, v in values.items() if v is not None))
    return env


def test_load_app_config(tmp_path, keypair):
    cfg = load_app_config(_write_env(tmp_path, keypair[0]))
    assert (cfg.app_id, cfg.slug, cfg.webhook_secret, cfg.model) == (123, "repofix-deepanshu", "whsec",
                                                                       "ollama-llama3.1-8b")
    assert "PRIVATE KEY" in cfg.private_key


def test_load_app_config_missing_key_names_key(tmp_path, keypair):
    with pytest.raises(AppConfigError) as err:
        load_app_config(_write_env(tmp_path, keypair[0], REPOFIX_WEBHOOK_SECRET=None))
    assert "REPOFIX_WEBHOOK_SECRET" in str(err.value) and "whsec" not in str(err.value)


def test_load_app_config_missing_file(tmp_path):
    with pytest.raises(AppConfigError) as err:
        load_app_config(tmp_path / "nope.env")
    assert "app-setup" in str(err.value)


def test_config_repr_hides_secrets(config):
    text = repr(config)
    assert "PRIVATE KEY" not in text and "'s'" not in json.dumps(text)
