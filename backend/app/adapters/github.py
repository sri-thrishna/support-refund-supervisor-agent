"""Customer case history from GitHub Issues (free) used as a lightweight ticketing system.

Convention for each ticket (issue) in GITHUB_REPO:
  labels: `customer:C-001`, optionally `intent:complaint` and `order:ORD-1001`
  title:  the case summary; issue state (open/closed) is the outcome.
"""
import re

import httpx

from ..config import settings
from .http import ExternalServiceError, call

_CID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class GitHubHistory:
    name = "github"

    def __init__(self, token: str | None = None, repo: str | None = None, client: httpx.Client | None = None):
        token, repo = token or settings.github_token, repo or settings.github_repo
        if not token or not repo:
            raise RuntimeError("HISTORY_BACKEND=github needs GITHUB_TOKEN and GITHUB_REPO")
        self.url = f"https://api.github.com/repos/{repo}/issues"
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "support-agent-mcp"}
        self.client = client or httpx.Client()

    def recent(self, customer_id: str, limit: int) -> list[dict]:
        if not _CID.match(customer_id):
            return []
        r = call("github", self.client, "GET", self.url, headers=self.headers, params={
            "labels": f"customer:{customer_id}", "state": "all", "sort": "created", "direction": "desc",
            "per_page": max(1, min(limit, 100))})
        try:
            issues = r.json()
        except ValueError as e:
            raise ExternalServiceError("github", "invalid JSON") from e
        return [_to_interaction(i) for i in issues if "pull_request" not in i][:limit]


def _label(issue: dict, prefix: str) -> str | None:
    for lb in issue.get("labels", []):
        name = lb["name"] if isinstance(lb, dict) else lb
        if name.startswith(prefix):
            return name[len(prefix):]
    return None


def _to_interaction(i: dict) -> dict:
    return {"intent": _label(i, "intent:") or "ticket", "order_id": _label(i, "order:"),
            "summary": (i.get("title") or "")[:200], "outcome": i.get("state", "open"),
            "created_at": i.get("created_at", ""), "ticket_url": i.get("html_url")}
