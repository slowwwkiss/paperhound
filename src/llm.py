"""Optional Gemini client (stdlib urllib only).

Used only when GEMINI_API_KEY is present in the environment. The key
is never logged, never written to a trace, and never stored in the
repo. Any failure (401/403/404/429/503/timeout) raises LLMError and
the caller falls back to the deterministic summariser.

`base_url` exists so the integration can be tested against a local
stub without a real key; production default is the real Gemini API.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

DEFAULT_MODEL = "gemini-3-flash-preview"
DEFAULT_BASE = "https://generativelanguage.googleapis.com"


class LLMError(Exception):
    pass


class GeminiClient:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE,
        timeout_s: int = 30,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    def generate(self, prompt: str) -> str:
        url = (
            f"{self.base_url}/v1beta/models/{self.model}:generateContent"
            f"?key={urllib.request.quote(self.api_key)}"
        )
        body = json.dumps(
            {"contents": [{"parts": [{"text": prompt}]}]}
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise LLMError(f"Gemini HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError(f"Gemini request failed: {exc}") from exc
        try:
            parts = payload["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"unexpected Gemini response shape: {payload!r:.200}") from exc
