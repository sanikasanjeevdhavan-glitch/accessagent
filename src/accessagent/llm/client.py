"""LLM access with JSON output, token accounting, and budget enforcement.

Providers:
- gemini: Google Gemini API (free tier), key in GEMINI_API_KEY.
- nim:    NVIDIA NIM OpenAI-compatible endpoint, key in NVIDIA_API_KEY.
- scripted: replays canned responses; used only by unit tests.
"""
from __future__ import annotations

import base64
import json
import os
import random
import re
import time
from collections import Counter
from typing import Callable

import httpx

from accessagent.config import get_settings
from accessagent.security.ratelimit import RunBudget

NIM_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

# Calls per model in this process (the evaluation reports which model actually answered,
# since free-tier quota limits can push a run onto a fallback model).
MODEL_CALLS: Counter = Counter()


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


def _human_content(user: str, images: list[dict] | None):
    """Text-only prompt, or text followed by inline images, audio or video (LangChain multimodal format)."""
    if not images:
        return user
    parts: list[dict] = [{"type": "text", "text": user}]
    for img in images:
        b64 = base64.b64encode(img["data"]).decode()
        if img["mime"].startswith("image/"):
            parts.append({"type": "image_url", "image_url": {"url": f"data:{img['mime']};base64,{b64}"}})
        else:  # audio / video for caption drafts
            parts.append({"type": "media", "mime_type": img["mime"], "data": b64})
    return parts


class LLMClient:
    def __init__(self, budget: RunBudget, provider: str | None = None,
                 scripted: Callable[[str, str, str], dict] | None = None):
        s = get_settings()
        self.budget = budget
        self.provider = provider or s.llm_provider
        self.scripted = scripted
        self.model = s.gemini_model if self.provider == "gemini" else s.nim_model
        self._gemini = None
        self.last_images: list[dict] = []
        self._models = [self.model] + [m.strip() for m in s.gemini_fallbacks.split(",") if m.strip()]

    def json(self, purpose: str, system: str, user: str, temperature: float = 0.1,
             images: list[dict] | None = None) -> dict:
        """Call the model and parse a JSON object from its reply. `images` ({"mime", "data"}) are sent
        with the prompt to providers that accept images (Gemini); others get the text only."""
        self.budget.check()
        t0 = time.time()
        self.last_images = list(images or [])
        if self.provider == "scripted":
            out = self.scripted(purpose, system, user)
            self.budget.record(purpose, len(system + user) // 4, len(json.dumps(out)) // 4, time.time() - t0)
            return out
        if self.provider == "gemini":
            text, tin, tout = self._call_gemini(system, user, temperature, images)
        elif self.provider == "nim":
            text, tin, tout = self._call_nim(system, user, temperature)
        else:
            raise LLMError(f"unknown provider {self.provider}")
        self.budget.record(purpose, tin, tout, time.time() - t0)
        MODEL_CALLS[self.model] += 1
        try:
            return _parse_json(text)
        except (json.JSONDecodeError, LLMError) as e:
            raise LLMError(f"{purpose}: could not parse model output ({e})") from e

    def _call_gemini(self, system: str, user: str, temperature: float,
                     images: list[dict] | None = None) -> tuple[str, int, int]:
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
                msg = self._invoke_with_backoff(system, _human_content(user, images))
                break
            except Exception as e:  # daily quota exhausted or model unavailable: move to the next model
                last = e
                self._models.pop(0)
                self._gemini = None
        else:
            raise LLMError(f"all Gemini models failed: {last}")
        usage = getattr(msg, "usage_metadata", None) or {}
        content = msg.content if isinstance(msg.content, str) else "".join(
            p.get("text", "") if isinstance(p, dict) else str(p) for p in msg.content)
        return content, usage.get("input_tokens", 0), usage.get("output_tokens", 0)

    def _invoke_with_backoff(self, system: str, user: str, attempts: int = 8):
        """Free-tier per-minute limits (e.g. 15 requests/min) return 429 RESOURCE_EXHAUSTED: wait
        (using the server's retry delay when given) and retry the same model. Only a daily quota
        or a non-transient error makes the caller fall back to the next model."""
        for attempt in range(attempts):
            try:
                return self._gemini.invoke([("system", system), ("human", user)])
            except Exception as e:
                msg = str(e)
                transient = any(t in msg for t in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE", "500", "overloaded"))
                daily = "PerDay" in msg or "per day" in msg.lower()
                if not transient or daily or attempt == attempts - 1:
                    raise
                m = re.search(r"retry in ([0-9.]+)s", msg)
                wait = float(m.group(1)) + 1 if m else 5 * 2 ** attempt
                time.sleep(min(90.0, wait) + random.uniform(0, 3))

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
