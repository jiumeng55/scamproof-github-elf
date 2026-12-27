"""Entrypoint: triage open issues and open a draft pull request for each fix."""

from __future__ import annotations

import json
import os
import re
import sys

from .github_client import GitHubClient, GitHubError
from .llm import ChatClient, LLMError
from .prompt import SYSTEM, triage_prompt
from .box_report import save_report
from datetime import datetime, timezone

MAX_FILES = 3
SKIP_LABEL = "elf:skip"
DONE_LABEL = "elf:pr"


def pick_files(client: GitHubClient, repo: str, branch: str, issue: dict) -> dict[str, str]:
    """Read a few small text files that look related to the issue."""
    words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", f"{issue.get('title','')} {issue.get('body','')}"))
    words = {w.lower() for w in words}

    scored = []
    for node in client.tree(repo, branch):
        path = node["path"]
        if node.get("size", 0) > 40_000:
            continue
        if not re.search(r"\.(py|js|ts|tsx|jsx|go|rs|rb|java|md|yml|yaml|json|toml)$", path):
            continue
        score = sum(1 for w in words if w in path.lower())
        scored.append((score, path))

    scored.sort(key=lambda item: (-item[0], len(item[1])))
    chosen = [p for _, p in scored[:MAX_FILES]]
    files = {}
    for path in chosen:
        try:
            files[path] = client.get_file(repo, path, branch)
        except GitHubError:
            continue
    return files


def parse_plan(text: str) -> dict | None:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n", "", text)
        text = re.sub(r"\n```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        return None
    try:
        plan = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if plan.get("action") not in {"fix", "skip"}:
        return None
    return plan


def handle_issue(client: GitHubClient, llm: ChatClient, repo: str, base: str, issue: dict) -> str:
    number = issue["number"]
    labels = {label["name"] for label in issue.get("labels", [])}
    if SKIP_LABEL in labels or DONE_LABEL in labels:
        return f"#{number} already handled"

    owner = repo.split("/")[0]
    existing = client._request("GET", f"repos/{repo}/pulls?state=open&head={owner}:elf/issue-{number}")
    if existing:
        return f"#{number} already has a PR: {existing[0]['html_url']}"

    files = pick_files(client, repo, base, issue)
    raw = llm.complete(SYSTEM, triage_prompt(repo, issue, files))
    plan = parse_plan(raw)
    if plan is None:
        return f"#{number} discarded an unparseable plan"
    if plan["action"] == "skip":
        client.add_label(repo, number, SKIP_LABEL)
        return f"#{number} skipped: {plan.get('reason', '')[:80]}"

    branch = f"elf/issue-{number}"
    client.create_branch(repo, branch, base)
    for item in plan.get("files", [])[:MAX_FILES]:
        client.put_file(repo, item["path"], item["content"], branch, f"elf: fix #{number} — {item['path']}")

    pr = client.create_pull(
        repo,
        title=plan.get("summary") or f"elf: fix #{number}",
        head=branch,
        base=base,
        body=f"Automated draft for #{number}.\n\n{plan.get('reason', '')}\n\nReview before marking ready.",
    )
    client.comment(repo, number, f"Opened a draft PR: {pr['html_url']}")
    client.add_label(repo, number, DONE_LABEL)
    return f"#{number} -> {pr['html_url']}"


def main() -> int:
    repo = os.environ.get("ELF_REPO")
    if not repo:
        print("ELF_REPO is not set", file=sys.stderr)
        return 2

    client = GitHubClient()
    llm = ChatClient()
    base = client.default_branch(repo)

    issues = [i for i in client.list_issues(repo) if "pull_request" not in i]
    if not issues:
        print("no open issues")
        return 0

    lines = []
    for issue in issues:
        try:
            line = handle_issue(client, llm, repo, base, issue)
        except (GitHubError, LLMError) as exc:
            line = f"#{issue['number']} failed: {exc}"
        print(line)
        lines.append(f"- {line}")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    report = f"# scamproof-elf run {stamp}\n\nRepo: {repo}\n\n" + "\n".join(lines) + "\n"
    runs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs")
    os.makedirs(runs, exist_ok=True)
    with open(os.path.join(runs, f"run-{stamp}.md"), "w") as fh:
        fh.write(report)
    try:
        file_id = save_report(f"run-{stamp}.md", report)
        if file_id:
            print(f"report saved to Box (file {file_id})")
    except Exception as exc:  # a report failure must not hide the run result
        print(f"Box report failed: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
