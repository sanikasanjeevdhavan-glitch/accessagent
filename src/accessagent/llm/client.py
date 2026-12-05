"""LLM access with JSON output, token accounting, and budget enforcement.

Providers:
- gemini: Google Gemini API (free tier), key in GEMINI_API_KEY.
- nim:    NVIDIA NIM OpenAI-compatible endpoint, key in NVIDIA_API_KEY.
- scripted: replays canned responses; used only by unit tests.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Callable

import httpx

from accessagent.config import get_settings
from accessagent.security.ratelimit import RunBudget

NIM_URL = "https://integrate.api.nvidia.com/v1/chat/completions"


class LLMError(Exception):
    pass


def _parse_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise LLMError(f"model did not return JSON: {text[:200]}")
    return json.loads(text[start:end + 1])


class LLMClient:
    def __init__(self, budget: RunBudget, provider: str | None = None,
                 scripted: Callable[[str, str, str], dict] | None = None):
        s = get_settings()
        self.budget = budget
        self.provider = provider or s.llm_provider
        self.scripted = scripted
        self.model = s.gemini_model if self.provider == "gemini" else s.nim_model
        self._gemini = None
        self._models = [self.model] + [m.strip() for m in s.gemini_fallbacks.split(",") if m.strip()]

    def json(self, purpose: str, system: str, user: str, temperature: float = 0.1) -> dict:
        """Call the model and parse a JSON object from its reply."""
        self.budget.check()
        t0 = time.time()
        if self.provider == "scripted":
            out = self.scripted(purpose, system, user)
            self.budget.record(purpose, len(system + user) // 4, len(json.dumps(out)) // 4, time.time() - t0)
            return out
        if self.provider == "gemini":
            text, tin, tout = self._call_gemini(system, user, temperature)
        elif self.provider == "nim":
            text, tin, tout = self._call_nim(system, user, temperature)
        else:
            raise LLMError(f"unknown provider {self.provider}")
        self.budget.record(purpose, tin, tout, time.time() - t0)
        try:
            return _parse_json(text)
        except (json.JSONDecodeError, LLMError) as e:
            raise LLMError(f"{purpose}: could not parse model output ({e})") from e

    def _call_gemini(self, system: str, user: str, temperature: float) -> tuple[str, int, int]:
        """Try the configured model, then the fallbacks (free-tier quotas differ per model)."""
        from langchain_google_genai import ChatGoogleGenerativeAI
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not key:
            raise LLMError("GEMINI_API_KEY is not set")
        last: Exception | None = None
        while self._models:
            if self._gemini is None:
                self.model = self._models[0]
                self._gemini = ChatGoogleGenerativeAI(model=self.model, temperature=temperature, max_retries=3,
                                                      google_api_key=key, response_mime_type="application/json")
            try:
                msg = self._gemini.invoke([("system", system), ("human", user)])
                break
            except Exception as e:  # quota exhausted or model unavailable: move to the next model
                last = e
                self._models.pop(0)
                self._gemini = None
        else:
            raise LLMError(f"all Gemini models failed: {last}")
        usage = getattr(msg, "usage_metadata", None) or {}
        content = msg.content if isinstance(msg.content, str) else "".join(
            p.get("text", "") if isinstance(p, dict) else str(p) for p in msg.content)
        return content, usage.get("input_tokens", 0), usage.get("output_tokens", 0)

    def _call_nim(self, system: str, user: str, temperature: float) -> tuple[str, int, int]:
        key = os.getenv("NVIDIA_API_KEY")
        if not key:
            raise LLMError("NVIDIA_API_KEY is not set")
        for attempt in range(4):
            r = httpx.post(NIM_URL, timeout=120, headers={"Authorization": f"Bearer {key}"}, json={
                "model": self.model, "temperature": temperature, "max_tokens": 4096,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            if r.status_code == 429:
                time.sleep(2 ** attempt * 3)
                continue
            r.raise_for_status()
            data = r.json()
            u = data.get("usage", {})
            return data["choices"][0]["message"]["content"], u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
        raise LLMError("NIM rate limited")
