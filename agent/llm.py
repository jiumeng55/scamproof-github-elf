"""Chat client with a primary model and a backup that takes over on failure."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


class LLMError(RuntimeError):
    pass


class ChatClient:
    def __init__(self) -> None:
        self.routes = []
        for name in ("PRIMARY", "BACKUP"):
            base = os.environ.get(f"LLM_{name}_BASE")
            model = os.environ.get(f"LLM_{name}_MODEL")
            # Key is optional: through a Sprites custom_api connector the gateway adds it.
            key = os.environ.get(f"LLM_{name}_KEY", "")
            if base and model:
                self.routes.append({"name": name.lower(), "base": base.rstrip("/"), "model": model, "key": key})
        if not self.routes:
            raise RuntimeError("No LLM route configured (LLM_PRIMARY_* / LLM_BACKUP_*).")

    def complete(self, system: str, user: str, max_tokens: int = 4000) -> str:
        errors = []
        for route in self.routes:
            try:
                return self._call(route, system, user, max_tokens)
            except Exception as exc:  # a dead route must not stop the run
                errors.append(f"{route['name']}: {exc}")
        raise LLMError("; ".join(errors))

    def _call(self, route: dict, system: str, user: str, max_tokens: int) -> str:
        payload = {
            "model": route["model"],
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        req = urllib.request.Request(
            f"{route['base']}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "scamproof-github-elf/0.1", **({"Authorization": f"Bearer {route['key']}"} if route["key"] else {})},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            raise LLMError(f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:300]}") from exc
        return data["choices"][0]["message"]["content"]
