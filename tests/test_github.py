import json

import httpx
import pytest
from helpers import make_repo

from repofix.github import FakeGitHub, GitHubClient, GitHubError, OwnerMismatch, parse_issue_url, preflight
from repofix.gitutil import git
from repofix.models import PullRequest, Review, ReviewComment
from repofix.workspace import Workspace

TOKEN = "ghp_SECRET123456789"
OWNER = "deepanshu-chauhan07"


def client(routes):
    def handler(request: httpx.Request):
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        key = (request.method, request.url.path)
        status, body = routes[key](request) if callable(routes[key]) else routes[key]
        return httpx.Response(status, json=body)
    return GitHubClient(TOKEN, transport=httpx.MockTransport(handler))


def test_parse_issue_url():
    assert parse_issue_url(f"https://github.com/{OWNER}/repofix-demo/issues/12") == (f"{OWNER}/repofix-demo", 12)
    for bad in [f"https://github.com/{OWNER}/repofix-demo/pull/12", "nonsense", "https://evil.com/a/b/issues/1"]:
        with pytest.raises(ValueError):
            parse_issue_url(bad)


def test_get_issue_maps_fields():
    gh = client({("GET", f"/repos/{OWNER}/demo/issues/3"): (200, {
        "number": 3, "title": "Bug", "body": None, "html_url": "https://github.com/x/issues/3",
        "labels": [{"name": "repofix"}]})})
    issue = gh.get_issue(f"{OWNER}/demo", 3)
    assert (issue.title, issue.body, issue.labels) == ("Bug", "", ["repofix"])


def test_get_issue_refuses_pull_request():
    gh = client({("GET", f"/repos/{OWNER}/demo/issues/3"): (200, {
        "number": 3, "title": "PR", "body": "", "html_url": "u", "labels": [], "pull_request": {}})})
    with pytest.raises(ValueError):
        gh.get_issue(f"{OWNER}/demo", 3)


def test_open_draft_pr_sends_draft_true():
    seen = {}

    def create(req):
        seen.update(json.loads(req.content))
        return 201, {"html_url": "https://github.com/x/pull/9"}

    gh = client({("POST", f"/repos/{OWNER}/demo/pulls"): create})
    url = gh.open_draft_pr(f"{OWNER}/demo", "repofix/issue-3", "main", "Fix", "body")
    assert url == "https://github.com/x/pull/9"
    assert seen == {"title": "Fix", "head": "repofix/issue-3", "base": "main", "body": "body", "draft": True}


def test_open_pr_returns_existing_pr():
    def existing(req):
        assert req.url.params["head"] == f"{OWNER}:repofix/issue-3"
        return 200, [{"html_url": "https://github.com/x/pull/4"}]

    gh = client({
        ("POST", f"/repos/{OWNER}/demo/pulls"): (422, {"message": "Validation Failed",
                                                     "errors": [{"message": "A pull request already exists"}]}),
        ("GET", f"/repos/{OWNER}/demo/pulls"): existing,
    })
    assert gh.open_draft_pr(f"{OWNER}/demo", "repofix/issue-3", "main", "Fix", "b") == "https://github.com/x/pull/4"


def test_api_error_has_no_token():
    gh = client({("POST", f"/repos/{OWNER}/demo/issues/3/comments"): (403, {"message": "Forbidden"})})
    with pytest.raises(GitHubError) as e:
        gh.comment(f"{OWNER}/demo", 3, "hi")
    assert "403" in str(e.value) and TOKEN not in str(e.value)


def test_comment_label_and_default_branch():
    sent = []
    gh = client({
        ("POST", f"/repos/{OWNER}/demo/issues/3/comments"): lambda r: (sent.append(json.loads(r.content)), (201, {}))[1],
        ("POST", f"/repos/{OWNER}/demo/issues/3/labels"): lambda r: (sent.append(json.loads(r.content)), (200, []))[1],
        ("GET", f"/repos/{OWNER}/demo"): (200, {"default_branch": "main"}),
    })
    gh.comment(f"{OWNER}/demo", 3, "hello")
    gh.add_label(f"{OWNER}/demo", 3, "needs-human")
    assert sent == [{"body": "hello"}, {"labels": ["needs-human"]}]
    assert gh.default_branch(f"{OWNER}/demo") == "main"
    assert gh.clone_url(f"{OWNER}/demo") == f"https://github.com/{OWNER}/demo.git"


def _gh_runner(login):
    def run(cmd):
        if cmd[:3] == ["gh", "api", "user"]:
            return login + "\n"
        if cmd[:3] == ["gh", "auth", "token"]:
            return TOKEN + "\n"
        raise AssertionError(cmd)
    return run


def test_preflight_returns_token_for_owner():
    assert preflight(f"{OWNER}/demo", OWNER, run=_gh_runner(OWNER)) == TOKEN


def test_preflight_rejects_other_account():
    with pytest.raises(OwnerMismatch):
        preflight(f"{OWNER}/demo", OWNER, run=_gh_runner("someone-else"))


def test_preflight_rejects_foreign_repo():
    with pytest.raises(OwnerMismatch):
        preflight("someone/else", OWNER, run=_gh_runner(OWNER))


def test_preflight_default_owner(monkeypatch):
    monkeypatch.delenv("REPOFIX_GITHUB_OWNER", raising=False)
    with pytest.raises(OwnerMismatch):
        preflight(f"{OWNER}/demo", run=_gh_runner("someone-else"))


def test_push_error_redacts_token(tmp_path):
    ws = Workspace.clone(str(make_repo(tmp_path, {"a.py": "x = 1\n"}, git=True)), tmp_path / "runs", 1)
    gh = GitHubClient(TOKEN, transport=httpx.MockTransport(lambda r: httpx.Response(500)),
                      git_remote=lambda repo: str(tmp_path / "does-not-exist.git"))
    with pytest.raises(GitHubError) as e:
        gh.push_branch(ws, f"{OWNER}/demo", "repofix/issue-1")
    assert TOKEN not in str(e.value)


def test_fake_github_urls_are_clearly_fake(tmp_path):
    from repofix.github import FakeGitHub
    fake = FakeGitHub({}, tmp_path)
    url = fake.open_draft_pr(f"{OWNER}/demo", "repofix/issue-1", "main", "t", "b")
    assert url.startswith("fake-github://") and "github.com" not in url


def test_get_pull_and_review():
    routes = {
        ("GET", "/repos/o/r/pulls/26"): (200, {
            "number": 26, "head": {"ref": "repofix/issue-1", "sha": "abc"}, "base": {"ref": "main"},
            "state": "open", "merged": False, "html_url": "https://github.com/o/r/pull/26"}),
        ("GET", "/repos/o/r/pulls/26/reviews/5"): (200, {
            "id": 5, "state": "CHANGES_REQUESTED", "body": None, "user": {"login": "alice"},
            "author_association": "COLLABORATOR"}),
        ("GET", "/repos/o/r/pulls/26/reviews/5/comments"): (200, [
            {"path": "shop/cart.py", "line": None, "original_line": 12, "body": "why?"}]),
    }
    gh = client(routes)
    assert gh.get_pull("o/r", 26) == PullRequest(26, "repofix/issue-1", "abc", "main", "open", False,
                                                 "https://github.com/o/r/pull/26")
    rv = gh.get_review("o/r", 26, 5)
    assert rv == Review(5, "changes_requested", "", "alice", "COLLABORATOR",
                        (ReviewComment("shop/cart.py", 12, "why?"),))


def test_get_review_error_has_no_token():
    gh = client({("GET", "/repos/o/r/pulls/26/reviews/5"): (404, {"message": "Not Found"})})
    with pytest.raises(GitHubError) as e:
        gh.get_review("o/r", 26, 5)
    assert TOKEN not in str(e.value) and "404" in str(e.value)


def _commit(ws, branch, rel, text):
    ws.write_file(rel, text)
    return ws.commit_branch(branch, f"edit {rel}")


def test_push_branch_without_force_is_rejected_on_divergence(tmp_path):
    src = make_repo(tmp_path, {"a.py": "x = 1\n"}, git=True)
    remote = tmp_path / "remote.git"
    git(["init", "-q", "--bare", str(remote)], tmp_path)
    gh = GitHubClient(TOKEN, transport=httpx.MockTransport(lambda r: httpx.Response(500)),
                      git_remote=lambda repo: str(remote))
    first = Workspace.clone(str(src), tmp_path / "runs", 1)
    _commit(first, "b", "a.py", "x = 2\n")
    gh.push_branch(first, f"{OWNER}/demo", "b")
    other = Workspace.clone(str(src), tmp_path / "runs", 2)
    tip = _commit(other, "b", "a.py", "x = 3\n")
    with pytest.raises(GitHubError):
        gh.push_branch(other, f"{OWNER}/demo", "b", force=False)
    gh.push_branch(other, f"{OWNER}/demo", "b")  # force (the default) still replaces it
    assert git(["rev-parse", "b"], remote).strip() == tip


def test_fake_github_push_is_real_and_rejects_non_fast_forward(tmp_path):
    src = make_repo(tmp_path, {"a.py": "x = 1\n"}, git=True)
    fake = FakeGitHub({}, src)
    ws = Workspace.clone(str(src), tmp_path / "runs", 1)
    sha = _commit(ws, "repofix/issue-1", "a.py", "x = 2\n")
    fake.push_branch(ws, f"{OWNER}/demo", "repofix/issue-1")
    assert git(["rev-parse", "repofix/issue-1"], src).strip() == sha
    url = fake.open_draft_pr(f"{OWNER}/demo", "repofix/issue-1", "main", "t", "b")
    assert url.endswith("/pull/101")
    pr = fake.get_pull(f"{OWNER}/demo", 101)
    assert (pr.head_ref, pr.head_sha, pr.state, pr.merged) == ("repofix/issue-1", sha, "open", False)
    # a person commits on the branch; a push from the old tip without force must not replace it
    human = Workspace.clone(str(src), tmp_path / "runs", 2)
    git(["checkout", "-q", "repofix/issue-1"], human.root)
    human_sha = _commit(human, "repofix/issue-1", "b.py", "y = 1\n")
    git(["push", "-q", str(src), "HEAD:refs/heads/repofix/issue-1"], human.root)
    _commit(ws, "repofix/issue-1", "a.py", "x = 3\n")
    with pytest.raises(GitHubError):
        fake.push_branch(ws, f"{OWNER}/demo", "repofix/issue-1", force=False)
    assert git(["rev-parse", "repofix/issue-1"], src).strip() == human_sha
