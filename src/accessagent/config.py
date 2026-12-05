"""Central configuration, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv(
        "DATABASE_URL", "postgresql://postgres@localhost:5432/accessagent"))
    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "gemini"))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    gemini_fallbacks: str = field(default_factory=lambda: os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite,gemini-3.8-flash"))
    nim_model: str = field(default_factory=lambda: os.getenv("NIM_MODEL", "meta/llama-3.3-70b-instruct"))
    chromium_path: str | None = field(default_factory=lambda: os.getenv("CHROMIUM_PATH") or None)
    sites_dir: Path = field(default_factory=lambda: Path(os.getenv("SITES_DIR", ROOT / "demo_sites")))
    workspaces_dir: Path = field(default_factory=lambda: Path(os.getenv("WORKSPACES_DIR", ROOT / "workspaces")))
    runs_dir: Path = field(default_factory=lambda: Path(os.getenv("RUNS_DIR", ROOT / "runs")))
    wcag_dir: Path = field(default_factory=lambda: Path(os.getenv("WCAG_DIR", ROOT / "data" / "wcag")))
    # Agent budgets (enforced in code, see security/ratelimit.py)
    max_fix_rounds: int = field(default_factory=lambda: int(os.getenv("MAX_FIX_ROUNDS", "3")))
    max_llm_calls_per_run: int = field(default_factory=lambda: int(os.getenv("MAX_LLM_CALLS_PER_RUN", "40")))
    max_tokens_per_run: int = field(default_factory=lambda: int(os.getenv("MAX_TOKENS_PER_RUN", "400000")))
    runs_per_hour: int = field(default_factory=lambda: int(os.getenv("RUNS_PER_HOUR", "30")))
    guardrails_enabled: bool = field(default_factory=lambda: _bool("GUARDRAILS_ENABLED", True))


def get_settings() -> Settings:
    return Settings()
