"""One client for every model: any OpenAI-compatible /chat/completions endpoint (Groq, Gemini, Ollama...).

A provider named NAME is configured by env vars NAME_BASE_URL, NAME_MODEL and NAME_API_KEY (optional
for Ollama), so swapping models is config only. No vendor SDK: one HTTPS POST is all it takes.
"""
import hashlib
import json
import os
import re
import time
from pathlib import Path

import httpx

DEFAULTS = {
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"),
    "ollama": ("http://localhost:11434/v1", "qwen2.5:3b"),
}


class LLM:
    def __init__(self, name, max_calls_per_day=50, timeout=40, cache_dir=None):
        base, model = DEFAULTS.get(name, ("", ""))
        env = name.upper()
        self.name = name
        self.base = os.getenv(f"{env}_BASE_URL", base).rstrip("/")
        self.model = os.getenv(f"{env}_MODEL", model)
        self.key = os.getenv(f"{env}_API_KEY", "")
        self.max_calls, self.timeout = max_calls_per_day, timeout
        self.cache = Path(cache_dir) if cache_dir else None   # evals only: re-runs cost no quota
        self.calls, self.day = 0, time.strftime("%F")

    def available(self):
        if self.name != "ollama" and not self.key:
            return "no API key"
        if time.strftime("%F") != self.day:
            self.calls, self.day = 0, time.strftime("%F")
        if self.calls >= self.max_calls:
            return f"daily cap of {self.max_calls} calls reached"   # quota guard: stop before the provider's 429
        return None

    def chat(self, system, user, cache_key=""):
        """Returns (text, tokens used). Raises on any HTTP or format problem: the caller falls back."""
        body = {"model": self.model, "temperature": 0.2, "max_tokens": 1000,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        path = None
        if self.cache:
            digest = hashlib.sha256(json.dumps([body, cache_key]).encode()).hexdigest()[:16]
            path = self.cache / f"{self.name}-{digest}.json"
            if path.exists():
                hit = json.loads(path.read_text())
                return hit["text"], hit["tokens"]
        self.calls += 1
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        timeout = httpx.Timeout(self.timeout, connect=5)   # unreachable: give up fast, the rules are waiting
        r = httpx.post(f"{self.base}/chat/completions", json=body, headers=headers, timeout=timeout)
        if r.status_code >= 400:   # keep the provider's reason (e.g. a 400 for JSON it couldn't validate)
            # Which limit was hit matters; the account id in Groq's message must not reach logs.
            raise RuntimeError(f"HTTP {r.status_code}: " + re.sub(r"\borg_\w+", "org_(hidden)", r.text)[:300])
        data = r.json()
        text, tokens = data["choices"][0]["message"]["content"], data.get("usage", {}).get("total_tokens", 0)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"text": text, "tokens": tokens}))
        return text, tokens
