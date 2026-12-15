"""GitHub App authentication: an App JWT, then a short-lived installation token per job.

The App must be registered under the owner's account (`allowed_owner()`), and a token is only issued
for repos the owner owns, through an installation on the owner's account. Errors never carry the JWT,
the token or the private key.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import jwt
from dotenv import dotenv_values

from repofix.github import API, allowed_owner

APP_DIR = Path.home() / ".config" / "repofix"
DEFAULT_MODEL = "ollama-llama3.1-8b"
REQUIRED = ["REPOFIX_APP_ID", "REPOFIX_APP_SLUG", "REPOFIX_APP_KEY_FILE", "REPOFIX_WEBHOOK_SECRET",
            "REPOFIX_SMEE_URL"]


class AppConfigError(RuntimeError):
    pass


class AppAuthError(RuntimeError):
    pass


@dataclass
class AppConfig:
    app_id: int
    slug: str
    private_key: str = field(repr=False)
    webhook_secret: str = field(repr=False)
    smee_url: str
    model: str = DEFAULT_MODEL


def load_app_config(env_file: Path = APP_DIR / "app.env") -> AppConfig:
    env_file = Path(env_file)
    if not env_file.exists():
        raise AppConfigError(f"{env_file} not found: run `repofix app-setup` first")
    values = dotenv_values(env_file)
    missing = [k for k in REQUIRED if not values.get(k)]
    if missing:
        raise AppConfigError(f"{env_file} is missing: {', '.join(missing)}")
    key_file = Path(values["REPOFIX_APP_KEY_FILE"]).expanduser()
    if not key_file.exists():
        raise AppConfigError(f"REPOFIX_APP_KEY_FILE points to a missing file: {key_file}")
    try:
        app_id = int(values["REPOFIX_APP_ID"])
    except ValueError:
        raise AppConfigError("REPOFIX_APP_ID must be a number") from None
    return AppConfig(app_id=app_id, slug=values["REPOFIX_APP_SLUG"], private_key=key_file.read_text(),
                     webhook_secret=values["REPOFIX_WEBHOOK_SECRET"], smee_url=values["REPOFIX_SMEE_URL"],
                     model=values.get("REPOFIX_MODEL") or DEFAULT_MODEL)


def app_jwt(app_id: int, private_key: str, now: int) -> str:
    """A JWT for the App, valid 10 minutes (issued 60 s in the past to allow for clock drift)."""
    return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": str(app_id)}, private_key, algorithm="RS256")


class AppAuth:
    def __init__(self, config: AppConfig, transport: httpx.BaseTransport | None = None,
                 clock: Callable[[], float] = time.time):
        self._config = config
        self._clock = clock
        self._http = httpx.Client(base_url=API, transport=transport, timeout=30, headers={
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})

    def _req(self, method: str, path: str, auth: bool = True) -> dict:
        headers = {"Authorization": f"Bearer {app_jwt(self._config.app_id, self._config.private_key, int(self._clock()))}"} if auth else {}
        try:
            resp = self._http.request(method, path, headers=headers)
        except httpx.HTTPError as e:
            raise AppAuthError(f"{method} {path}: {type(e).__name__}") from None
        if resp.status_code >= 400:
            try:
                msg = str(resp.json().get("message", ""))[:200]
            except ValueError:
                msg = ""
            raise AppAuthError(f"{method} {path}: {resp.status_code} {msg}")
        return resp.json()

    def check_app(self) -> None:
        """Refuse to work for an App that is not registered under the owner's account."""
        owner = (self._req("GET", "/app").get("owner") or {}).get("login")
        if owner != allowed_owner():
            raise AppAuthError(f"the GitHub App belongs to {owner!r}, not {allowed_owner()!r}")

    def installation_token(self, repo: str) -> str:
        owner = allowed_owner()
        if repo.split("/", 1)[0] != owner:
            raise AppAuthError(f"refusing {repo}: RepoFix only works on repos owned by {owner}")
        inst = self._req("GET", f"/repos/{repo}/installation")
        account = (inst.get("account") or {}).get("login")
        if account != owner:
            raise AppAuthError(f"the App installation for {repo} belongs to {account!r}, not {owner!r}")
        token = self._req("POST", f"/app/installations/{inst['id']}/access_tokens").get("token")
        if not token:
            raise AppAuthError("GitHub returned no installation token")
        return token

    def bot_identity(self) -> tuple[str, str]:
        """Commit author for the App's bot user, so commits show as <slug>[bot]."""
        login = f"{self._config.slug}[bot]"
        user = self._req("GET", f"/users/{login}", auth=False)
        return login, f"{user['id']}+{login}@users.noreply.github.com"
