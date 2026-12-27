"""Public, read-only status page for the elf. Serves on :8080, the Sprite URL's default.

It shows live issue/PR state from the demo repo (read through the GitHub connector
gateway, so no token here either) and the latest run report. It cannot trigger a run.
"""

from __future__ import annotations

import glob
import html
import json
import os
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GH = os.environ.get("SPRITES_GITHUB_GATEWAY", "").rstrip("/")
REPO = os.environ.get("ELF_REPO", "jiumeng55/elf-demo-target")
CODE = "https://github.com/jiumeng55/scamproof-github-elf"
RUNS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs")
_cache: dict = {"t": 0, "issues": []}


def _get(path: str):
    req = urllib.request.Request(f"{GH}/{path.lstrip('/')}", headers={"User-Agent": "scamproof-elf-web", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def issues() -> list[dict]:
    if time.time() - _cache["t"] > 60 and GH:
        try:
            _cache["issues"] = _get(f"/repos/{REPO}/issues?state=all&per_page=50")
            _cache["t"] = time.time()
        except Exception:
            pass
    return _cache["issues"]


def verdict(item: dict) -> str:
    labels = {lab["name"] for lab in item.get("labels", [])}
    if "elf:skip" in labels:
        return '<span class="bad">skipped: prompt injection / not actionable</span>'
    if "elf:pr" in labels:
        return '<span class="ok">fixed, draft PR opened</span>'
    return '<span class="wait">waiting for next run</span>'


def page() -> str:
    rows_issues, rows_prs = [], []
    for it in sorted(issues(), key=lambda x: x["number"]):
        link = f'<a href="{html.escape(it["html_url"])}">#{it["number"]}</a>'
        title = html.escape(it["title"])
        if "pull_request" in it:
            rows_prs.append(f"<tr><td>{link}</td><td>{title}</td><td>{it['state']}</td></tr>")
        else:
            rows_issues.append(f"<tr><td>{link}</td><td>{title}</td><td>{verdict(it)}</td></tr>")
    reports = sorted(glob.glob(os.path.join(RUNS, "run-*.md")))
    last = html.escape(open(reports[-1]).read()) if reports else "No run yet."
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Scam-proof GitHub Elf</title><style>
body{{font:16px/1.5 system-ui,sans-serif;max-width:820px;margin:2rem auto;padding:0 1rem;color:#1a1a1a}}
h1{{margin-bottom:.2rem}} table{{border-collapse:collapse;width:100%;margin:.5rem 0 1.5rem}}
td,th{{border-bottom:1px solid #ddd;padding:.4rem;text-align:left;vertical-align:top}}
.ok{{color:#0a7d32}} .bad{{color:#b3261e;font-weight:600}} .wait{{color:#777}}
pre{{background:#f5f5f5;padding:1rem;overflow:auto;white-space:pre-wrap}} .pill{{display:inline-block;background:#eef;border-radius:1rem;padding:0 .6rem;margin-right:.3rem}}
</style></head><body>
<h1>🧝 Scam-proof GitHub Elf</h1>
<p>An issue-triage agent running on this Fly.io Sprite. It turns real bug reports into draft PRs and refuses prompt-injected issues.
It holds <b>no GitHub, Box or LLM key</b>: every call goes through Sprites connectors, so a poisoned issue has nothing to steal.</p>
<p><span class="pill">GitHub connector</span><span class="pill">Box connector</span><span class="pill">Custom API connector (LLM)</span></p>
<p>Watching <a href="https://github.com/{REPO}">{REPO}</a> · <a href="{CODE}">source code</a></p>
<h2>Issues the elf triaged (live)</h2><table><tr><th>Issue</th><th>Title</th><th>Elf verdict</th></tr>{''.join(rows_issues)}</table>
<h2>Pull requests the elf opened (live)</h2><table><tr><th>PR</th><th>Title</th><th>State</th></tr>{''.join(rows_prs)}</table>
<h2>Latest run report</h2><p>Every run also saves this report to Box.</p><pre>{last}</pre>
</body></html>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = page().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), H).serve_forever()
