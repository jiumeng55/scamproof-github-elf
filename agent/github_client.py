"""GitHub REST client that talks to the Sprite connector gateway.

On a Fly.io Sprite the GitHub connector exposes an authenticated proxy at
    http://sprite.internal/v1/gateway/github/<connector-id>
The proxy adds the OAuth credential on the wire, so this process never holds a
GitHub token. For local development only, GITHUB_TOKEN may be used instead.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class GitHubError(RuntimeError):
    def __init__(self, status: int, method: str, path: str, body: str):
        super().__init__(f"{method} {path} -> {status}: {body[:400]}")
        self.status = status


class GitHubClient:
    def __init__(self, gateway: str | None = None, token: str | None = None):
        self.gateway = (gateway or os.environ.get("SPRITES_GITHUB_GATEWAY") or "").rstrip("/")
        self.token = token or os.environ.get("GITHUB_TOKEN")
        if not self.gateway and not self.token:
            raise RuntimeError(
                "Set SPRITES_GITHUB_GATEWAY (on a Sprite) or GITHUB_TOKEN (local dev)."
            )

    # -- transport ---------------------------------------------------------
    def _request(self, method: str, path: str, payload: dict | None = None) -> Any:
        if self.gateway:
            url = f"{self.gateway}/{path.lstrip('/')}"
            headers = {"Accept": "application/vnd.github+json", "User-Agent": "scamproof-github-elf/0.1"}
        else:
            url = f"https://api.github.com/{path.lstrip('/')}"
            headers = {
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
            }
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raise GitHubError(exc.code, method, path, exc.read().decode(errors="replace")) from exc
        return json.loads(raw) if raw else None

    # -- reads -------------------------------------------------------------
    def list_issues(self, repo: str, state: str = "open", labels: str | None = None) -> list[dict]:
        query = {"state": state, "per_page": "30"}
        if labels:
            query["labels"] = labels
        return self._request("GET", f"repos/{repo}/issues?{urllib.parse.urlencode(query)}")

    def get_issue(self, repo: str, number: int) -> dict:
        return self._request("GET", f"repos/{repo}/issues/{number}")

    def default_branch(self, repo: str) -> str:
        return self._request("GET", f"repos/{repo}")["default_branch"]

    def tree(self, repo: str, branch: str) -> list[dict]:
        data = self._request("GET", f"repos/{repo}/git/trees/{branch}?recursive=1")
        return [n for n in data.get("tree", []) if n.get("type") == "blob"]

    def get_file(self, repo: str, path: str, ref: str) -> str:
        data = self._request("GET", f"repos/{repo}/contents/{path}?ref={urllib.parse.quote(ref)}")
        return base64.b64decode(data["content"]).decode(errors="replace")

    # -- writes ------------------------------------------------------------
    def create_branch(self, repo: str, branch: str, from_branch: str) -> None:
        sha = self._request("GET", f"repos/{repo}/git/ref/heads/{from_branch}")["object"]["sha"]
        self._request("POST", f"repos/{repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": sha})

    def put_file(self, repo: str, path: str, content: str, branch: str, message: str) -> None:
        body = {
            "message": message,
            "content": base64.b64encode(content.encode()).decode(),
            "branch": branch,
        }
        existing = self._request("GET", f"repos/{repo}/contents/{path}?ref={branch}")
        if isinstance(existing, dict) and existing.get("sha"):
            body["sha"] = existing["sha"]
        self._request("PUT", f"repos/{repo}/contents/{path}", body)

    def create_pull(self, repo: str, title: str, head: str, base: str, body: str) -> dict:
        return self._request(
            "POST",
            f"repos/{repo}/pulls",
            {"title": title, "head": head, "base": base, "body": body, "draft": True},
        )

    def add_label(self, repo: str, number: int, label: str) -> None:
        self._request("POST", f"/repos/{repo}/issues/{number}/labels", {"labels": [label]})

    def comment(self, repo: str, number: int, body: str) -> None:
        self._request("POST", f"repos/{repo}/issues/{number}/comments", {"body": body})
