"""Guardrails: per-user rate limit (stored in Postgres, so it survives
restarts) and a per-run budget on LLM calls and tokens."""
from __future__ import annotations

from dataclasses import dataclass, field


class RateLimitExceeded(Exception):
    pass


class BudgetExceeded(Exception):
    pass


RATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS rate_events (
    id BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL,
    action TEXT NOT NULL,
    at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS rate_events_user_at ON rate_events (user_id, at);
"""


class RateLimiter:
    def __init__(self, conn, limit_per_hour: int):
        self.conn = conn
        self.limit = limit_per_hour
        with conn.cursor() as cur:
            cur.execute(RATE_SCHEMA, prepare=False)
        conn.commit()

    def check_and_record(self, user_id: str, action: str = "run") -> None:
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) AS n FROM rate_events WHERE user_id=%s AND action=%s AND at > now() - interval '1 hour'",
                        (user_id, action))
            row = cur.fetchone()
            used = row['n'] if isinstance(row, dict) else row[0]
            if used >= self.limit:
                self.conn.commit()
                raise RateLimitExceeded(f"{user_id} has used {used}/{self.limit} {action}s this hour")
            cur.execute("INSERT INTO rate_events (user_id, action) VALUES (%s, %s)", (user_id, action))
        self.conn.commit()


@dataclass
class RunBudget:
    max_calls: int
    max_tokens: int
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    log: list[dict] = field(default_factory=list)

    def check(self) -> None:
        if self.calls >= self.max_calls:
            raise BudgetExceeded(f"LLM call budget reached ({self.max_calls})")
        if self.input_tokens + self.output_tokens >= self.max_tokens:
            raise BudgetExceeded(f"token budget reached ({self.max_tokens})")

    def record(self, purpose: str, input_tokens: int, output_tokens: int, latency_s: float) -> None:
        self.calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.latency_s += latency_s
        self.log.append({"purpose": purpose, "in": input_tokens, "out": output_tokens, "s": round(latency_s, 2)})

    def to_dict(self) -> dict:
        return {"calls": self.calls, "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "llm_latency_s": round(self.latency_s, 2)}
