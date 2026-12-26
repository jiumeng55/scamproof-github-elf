"""Save each run's report to Box through the Sprites Box connector (no Box token on the Sprite)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid

FOLDER = "scamproof-elf-reports"
UA = {"User-Agent": "scamproof-github-elf/0.1"}


def _req(url: str, data: bytes | None = None, headers: dict | None = None, method: str = "GET") -> dict:
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})}, method=method)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read() or b"{}")


def _folder_id(gw: str) -> str:
    items = _req(f"{gw}/2.0/folders/0/items?limit=1000").get("entries", [])
    for item in items:
        if item["type"] == "folder" and item["name"] == FOLDER:
            return item["id"]
    body = json.dumps({"name": FOLDER, "parent": {"id": "0"}}).encode()
    return _req(f"{gw}/2.0/folders", body, {"Content-Type": "application/json"}, "POST")["id"]


def save_report(name: str, text: str) -> str | None:
    """Upload a report; return the Box file id, or None when Box is not configured."""
    gw = os.environ.get("SPRITES_BOX_GATEWAY", "").rstrip("/")
    if not gw:
        return None
    parent = _folder_id(gw)
    boundary = uuid.uuid4().hex
    attrs = json.dumps({"name": name, "parent": {"id": parent}})
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"attributes\"\r\n\r\n{attrs}\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
        f"Content-Type: text/markdown\r\n\r\n{text}\r\n--{boundary}--\r\n"
    ).encode()
    out = _req(f"{gw}/upload/files/content", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}, "POST")
    return out["entries"][0]["id"]
