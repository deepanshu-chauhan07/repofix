"""GitHub access. Writes happen only as the owner's account, on the owner's repos."""

from __future__ import annotations

import base64
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import httpx

from repofix.gitutil import GitError, git
from repofix.models import Issue, PullRequest, Review, ReviewComment
from repofix.workspace import Workspace

API = "https://api.github.com"
DEFAULT_OWNER = "deepanshu-chauhan07"
MAX_REVIEW_COMMENTS = 50
ISSUE_URL = re.compile(r"^https://github\.com/([\w.-]+)/([\w.-]+)/issues/(\d+)/?$")


class GitHubError(RuntimeError):
    pass


class OwnerMismatch(RuntimeError):
    pass


def parse_issue_url(url: str) -> tuple[str, int]:
    m = ISSUE_URL.match(url.strip())
    if not m:
        raise ValueError(f"not a GitHub issue URL: {url!r}")
    return f"{m.group(1)}/{m.group(2)}", int(m.group(3))


def allowed_owner(owner: str | None = None) -> str:
    return owner or os.environ.get("REPOFIX_GITHUB_OWNER") or DEFAULT_OWNER


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise GitHubError(f"{' '.join(cmd[:3])} failed: {proc.stderr.strip()[:300]}")
    return proc.stdout


def preflight(repo: str, owner: str | None = None, run: Callable[[list[str]], str] = _run) -> str:
    """Refuse unless the active gh account is the owner and the repo belongs to the owner. Returns the token."""
    owner = allowed_owner(owner)
    login = run(["gh", "api", "user", "--jq", ".login"]).strip()
    if login != owner:
        raise OwnerMismatch(f"the active GitHub account is {login!r}; RepoFix only writes as {owner!r}. "
                            f"Run `gh auth switch` to the right account.")
    if repo.split("/")[0] != owner:
        raise OwnerMismatch(f"{repo} does not belong to {owner}; RepoFix only works on the owner's repos")
    return run(["gh", "auth", "token"]).strip()


class GitHubAPI(Protocol):
    def get_issue(self, repo: str, number: int) -> Issue: ...
    def comment(self, repo: str, number: int, body: str) -> None: ...
    def add_label(self, repo: str, number: int, label: str) -> None: ...
    def push_branch(self, ws: Workspace, repo: str, branch: str, force: bool = True) -> None: ...
    def get_pull(self, repo: str, number: int) -> PullRequest: ...
    def get_review(self, repo: str, number: int, review_id: int) -> Review: ...
    def open_draft_pr(self, repo: str, branch: str, base: str, title: str, body: str) -> str: ...
    def default_branch(self, repo: str) -> str: ...
    def clone_url(self, repo: str) -> str: ...
    def auth_header(self) -> str | None: ...


class GitHubClient:
    def __init__(
        self,
        token: str,
        transport: httpx.BaseTransport | None = None,
        git_remote: Callable[[str], str] | None = None,
    ):
        self._token = token
        self._http = httpx.Client(
            base_url=API,
            transport=transport,
            timeout=30,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        self._git_remote = git_remote or self.clone_url

    def _redact(self, text: str) -> str:
        header = self.auth_header() or ""
        return text.replace(self._token, "***").replace(header, "***") if self._token else text

    def _req(self, method: str, path: str, **kw) -> httpx.Response:
        resp = self._http.request(method, path, **kw)
        if resp.status_code >= 400:
            try:
                msg = resp.json().get("message", "")
            except ValueError:
                msg = ""
            raise GitHubError(self._redact(f"{method} {path}: {resp.status_code} {msg}"))
        return resp

    def get_issue(self, repo: str, number: int) -> Issue:
        data = self._req("GET", f"/repos/{repo}/issues/{number}").json()
        if "pull_request" in data:
            raise ValueError(f"{repo}#{number} is a pull request, not an issue")
        return Issue(repo, data["number"], data["title"], data.get("body") or "", data["html_url"],
                     [lbl["name"] for lbl in data.get("labels", [])])

    def comment(self, repo: str, number: int, body: str) -> None:
        self._req("POST", f"/repos/{repo}/issues/{number}/comments", json={"body": body})

    def add_label(self, repo: str, number: int, label: str) -> None:
        self._req("POST", f"/repos/{repo}/issues/{number}/labels", json={"labels": [label]})

    def default_branch(self, repo: str) -> str:
        return self._req("GET", f"/repos/{repo}").json()["default_branch"]

    def clone_url(self, repo: str) -> str:
        return f"https://github.com/{repo}.git"

    def auth_header(self) -> str | None:
        basic = base64.b64encode(f"x-access-token:{self._token}".encode()).decode()
        return f"Authorization: Basic {basic}"

    def get_pull(self, repo: str, number: int) -> PullRequest:
        d = self._req("GET", f"/repos/{repo}/pulls/{number}").json()
        return PullRequest(int(d["number"]), d["head"]["ref"], d["head"]["sha"], d["base"]["ref"], d["state"],
                           bool(d.get("merged")), d["html_url"])

    def get_review(self, repo: str, number: int, review_id: int) -> Review:
        d = self._req("GET", f"/repos/{repo}/pulls/{number}/reviews/{review_id}").json()
        raw = self._req("GET", f"/repos/{repo}/pulls/{number}/reviews/{review_id}/comments",
                        params={"per_page": MAX_REVIEW_COMMENTS}).json()
        comments = tuple(ReviewComment(c.get("path", ""), c.get("line") or c.get("original_line"), c.get("body") or "")
                         for c in raw[:MAX_REVIEW_COMMENTS])
        return Review(int(d["id"]), str(d.get("state", "")).lower(), d.get("body") or "",
                      (d.get("user") or {}).get("login", ""), d.get("author_association", ""), comments)

    def push_branch(self, ws: Workspace, repo: str, branch: str, force: bool = True) -> None:
        """Push HEAD to `branch`. Review rounds pass force=False so a person's newer commits are never lost."""
        pre = ["-c", f"http.extraHeader={self.auth_header()}"]
        flags = ["--force"] if force else []
        try:
            git(["push", "-q", *flags, self._git_remote(repo), f"HEAD:refs/heads/{branch}"], ws.root, pre=pre)
        except GitError as e:
            raise GitHubError(self._redact(str(e))) from None

    def open_draft_pr(self, repo: str, branch: str, base: str, title: str, body: str) -> str:
        payload = {"title": title, "head": branch, "base": base, "body": body, "draft": True}
        resp = self._http.post(f"/repos/{repo}/pulls", json=payload)
        if resp.status_code == 201:
            return resp.json()["html_url"]
        if resp.status_code == 422 and "already exists" in resp.text:
            owner = repo.split("/")[0]
            pulls = self._req("GET", f"/repos/{repo}/pulls", params={"head": f"{owner}:{branch}", "state": "open"})
            if pulls.json():
                return pulls.json()[0]["html_url"]
        raise GitHubError(self._redact(f"POST /repos/{repo}/pulls: {resp.status_code}"))


@dataclass
class FakeGitHub:
    """In-memory GitHub for tests and offline demos. Clones come from a local repo."""

    issues: dict[tuple[str, int], Issue]
    clone_source: Path
    comments: list[tuple[str, int, str]] = field(default_factory=list)
    labels: list[tuple[str, int, str]] = field(default_factory=list)
    prs: list[dict] = field(default_factory=list)
    pushes: list[tuple[str, str, str]] = field(default_factory=list)
    pulls: dict[tuple[str, int], PullRequest] = field(default_factory=dict)
    reviews: dict[tuple[str, int, int], Review] = field(default_factory=dict)

    def get_issue(self, repo: str, number: int) -> Issue:
        return self.issues[(repo, number)]

    def comment(self, repo: str, number: int, body: str) -> None:
        self.comments.append((repo, number, body))

    def add_label(self, repo: str, number: int, label: str) -> None:
        self.labels.append((repo, number, label))

    def push_branch(self, ws: Workspace, repo: str, branch: str, force: bool = True) -> None:
        """Push for real into the local source repo (when it is one), so later clones see the branch."""
        if (Path(self.clone_source) / ".git").exists():
            flags = ["--force"] if force else []
            try:
                git(["push", "-q", *flags, str(self.clone_source), f"HEAD:refs/heads/{branch}"], ws.root)
            except GitError as e:
                raise GitHubError(str(e)) from None
        self.pushes.append((repo, branch, git(["rev-parse", "HEAD"], ws.root).strip()))

    def open_draft_pr(self, repo: str, branch: str, base: str, title: str, body: str) -> str:
        for pr in self.prs:
            if pr["repo"] == repo and pr["branch"] == branch:
                return pr["url"]
        number = 101 + len(self.prs)  # unlike issue numbers in tests, so a PR is never mistaken for an issue
        url = f"fake-github://{repo}/pull/{number}"
        self.prs.append({"repo": repo, "branch": branch, "base": base, "title": title, "body": body, "url": url,
                         "number": number})
        head = self.pushes[-1][2] if self.pushes else ""
        self.pulls[(repo, number)] = PullRequest(number, branch, head, base, "open", False, url)
        return url

    def get_pull(self, repo: str, number: int) -> PullRequest:
        return self.pulls[(repo, number)]

    def get_review(self, repo: str, number: int, review_id: int) -> Review:
        return self.reviews[(repo, number, review_id)]

    def default_branch(self, repo: str) -> str:
        return "main"

    def clone_url(self, repo: str) -> str:
        return str(self.clone_source)

    def auth_header(self) -> str | None:
        return None
