"""Register the RepoFix GitHub App under the owner's account with GitHub's manifest flow.

`repofix app-setup` serves a local page that posts the App manifest to GitHub. The owner confirms in the
browser, GitHub redirects back with a one-time code, and the code is exchanged for the App's id, private
key and webhook secret. They are saved outside the repo with owner-only permissions.
"""

from __future__ import annotations

import html
import json
import os
import secrets
from collections.abc import Callable
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from repofix.app_auth import APP_DIR, DEFAULT_MODEL
from repofix.github import API, allowed_owner

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>RepoFix App setup</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem}}
code{{font-family:ui-monospace,monospace}}</style></head>
<body>{body}</body></html>"""


def build_manifest(owner: str, smee_url: str, redirect_url: str) -> dict:
    return {
        "name": f"RepoFix {owner}",
        "url": f"https://github.com/{owner}",
        "hook_attributes": {"url": smee_url, "active": True},
        "redirect_url": redirect_url,
        "public": False,
        "default_permissions": {"issues": "write", "pull_requests": "write", "contents": "write",
                                "metadata": "read"},
        "default_events": ["issues", "pull_request", "pull_request_review"],
    }


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(path, 0o600)


def save_app_credentials(conversion: dict, smee_url: str, app_dir: Path = APP_DIR,
                         model: str = DEFAULT_MODEL) -> Path:
    """Write app.env and app-key.pem (mode 600). Refuses an App owned by anyone but allowed_owner()."""
    owner = (conversion.get("owner") or {}).get("login")
    if owner != allowed_owner():
        raise ValueError(f"the new App belongs to {owner!r}, not {allowed_owner()!r}; nothing was saved")
    app_dir = Path(app_dir)
    app_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = app_dir / "app-key.pem"
    env = app_dir / "app.env"
    _write_private(key, conversion["pem"])
    _write_private(env, "".join(f"{k}={v}\n" for k, v in {
        "REPOFIX_APP_ID": conversion["id"],
        "REPOFIX_APP_SLUG": conversion["slug"],
        "REPOFIX_APP_KEY_FILE": key,
        "REPOFIX_WEBHOOK_SECRET": conversion["webhook_secret"],
        "REPOFIX_SMEE_URL": smee_url,
        "REPOFIX_MODEL": model,
    }.items()))
    return env


def create_setup_app(owner: str, smee_url: str, port: int, on_done: Callable[[Path], None],
                     transport: httpx.BaseTransport | None = None, app_dir: Path = APP_DIR) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None)
    state = secrets.token_urlsafe(24)
    manifest = build_manifest(owner, smee_url, f"http://127.0.0.1:{port}/callback")

    @app.get("/", response_class=HTMLResponse)
    def start():
        value = html.escape(json.dumps(manifest), quote=True)
        return PAGE.format(body=(
            f"<h1>Register the RepoFix GitHub App</h1>"
            f"<p>This creates a private GitHub App named <code>{html.escape(manifest['name'])}</code> on the "
            f"account <code>{html.escape(owner)}</code>. Check that you are signed in to GitHub as that "
            f"account, then continue.</p>"
            f'<form method="post" action="https://github.com/settings/apps/new?state={state}">'
            f'<input type="hidden" name="manifest" value="{value}">'
            f"<button type=\"submit\">Continue on GitHub</button></form>"))

    @app.get("/callback", response_class=HTMLResponse)
    def callback(code: str, state: str = ""):
        if not secrets.compare_digest(state, app.state.expected):
            raise HTTPException(400, "state does not match; start again from the setup page")
        with httpx.Client(base_url=API, transport=transport, timeout=30) as client:
            resp = client.post(f"/app-manifests/{code}/conversions",
                               headers={"Accept": "application/vnd.github+json"})
        if resp.status_code >= 400:
            raise HTTPException(502, f"GitHub refused the code ({resp.status_code}); start again")
        conversion = resp.json()
        try:
            env = save_app_credentials(conversion, smee_url, app_dir)
        except ValueError as e:
            raise HTTPException(403, str(e)) from None
        on_done(env)
        install = html.escape(f"{conversion['html_url']}/installations/new")
        return PAGE.format(body=(
            f"<h1>App created</h1><p>Credentials were saved to <code>{html.escape(str(env))}</code>.</p>"
            f"<p>Next: <a href=\"{install}\">install the App</a> and choose <b>Only select repositories</b> "
            f"→ <code>repofix-demo</code>. You can close this tab.</p>"))

    app.state.expected = state
    return app
