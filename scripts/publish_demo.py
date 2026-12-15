"""Create or update the demo repo on the owner's GitHub account: code, labels and one issue per catalog case.

    uv run python scripts/publish_demo.py [--name repofix-demo] [--public]

Safe to rerun. An existing repo gets the current demo code as a normal commit on main (never a force push).
Issues are created in catalog order and each GitHub number is checked against the catalog; the script stops
before creating anything if the numbers cannot match.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from repofix.demo import build_demo, load_cases, plan_issues, sync_tree
from repofix.github import GitHubClient, allowed_owner, preflight
from repofix.gitutil import GitError

LABELS = {
    "repofix": ("1f6fd1", "Issue for RepoFix to work on"),
    "needs-human": ("b42323", "RepoFix handed this to a person"),
}


def gh(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=check)


def _numbers(kind: str, repo: str) -> list[tuple[str, int]]:
    out = gh(kind, "list", "--repo", repo, "--state", "all", "--limit", "500", "--json", "title,number").stdout
    return [(i["title"], i["number"]) for i in json.loads(out)]


def sync_code(repo: str, token: str) -> bool:
    client = GitHubClient(token)
    header = client.auth_header()
    try:
        return sync_tree(f"https://github.com/{repo}.git", header)
    except GitError as e:
        raise SystemExit(str(e).replace(token, "***").replace(header or "", "***")) from None


def publish_demo(name: str = "repofix-demo", private: bool = True) -> list[str]:
    repo = f"{allowed_owner()}/{name}"
    token = preflight(repo)  # refuses unless the active gh account is the owner
    exists = gh("repo", "view", repo, check=False).returncode == 0
    # Issues and pull requests share one number sequence on GitHub. Check the plan before writing anything.
    existing = _numbers("pr", repo) + _numbers("issue", repo) if exists else []
    planned = plan_issues(existing, load_cases())
    if not exists:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / name
            build_demo(src)
            gh("repo", "create", repo, "--private" if private else "--public", "--source", str(src), "--push",
               "--description", "Demo client repo for RepoFix: a small shop service with planted bugs.")
        print(f"created {repo}")
    else:
        print("code: updated" if sync_code(repo, token) else "code: already up to date")
    for label, (color, desc) in LABELS.items():
        gh("label", "create", label, "--repo", repo, "--color", color, "--description", desc, "--force")
    urls = []
    for case in planned:
        url = gh("issue", "create", "--repo", repo, "--title", case.title, "--body", case.body,
                 "--label", "repofix").stdout.strip()
        number = int(url.rstrip("/").rsplit("/", 1)[1])
        if number != case.issue_number:
            raise SystemExit(f"{case.id} was created as #{number}, expected #{case.issue_number}; stopping")
        urls.append(url)
        print(f"{case.id}: {url}")
    return urls


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="repofix-demo")
    parser.add_argument("--public", action="store_true", help="only used when creating the repo; default private")
    a = parser.parse_args()
    print(f"{len(publish_demo(a.name, private=not a.public))} new issues")
