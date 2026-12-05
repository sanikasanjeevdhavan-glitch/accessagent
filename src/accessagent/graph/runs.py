"""Run records for the UI (the full run state lives in the LangGraph checkpoint)."""
from __future__ import annotations

import json

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    project TEXT NOT NULL,
    user_id TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'fix',
    status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    summary JSONB NOT NULL DEFAULT '{}'::jsonb
);
"""


def setup(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(SCHEMA, prepare=False)


def create(conn, run_id: str, project: str, user_id: str, mode: str = "fix") -> None:
    with conn.cursor() as cur:
        cur.execute("INSERT INTO runs (id, project, user_id, mode, status) VALUES (%s,%s,%s,%s,'running')",
                    (run_id, project, user_id, mode))


def update(conn, run_id: str, status: str, summary: dict | None = None) -> None:
    with conn.cursor() as cur:
        if summary is None:
            cur.execute("UPDATE runs SET status=%s, updated_at=now() WHERE id=%s", (status, run_id))
        else:
            cur.execute("UPDATE runs SET status=%s, summary=%s, updated_at=now() WHERE id=%s",
                        (status, json.dumps(summary, default=str), run_id))


def get(conn, run_id: str) -> dict | None:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM runs WHERE id=%s", (run_id,))
        return cur.fetchone()


def recent(conn, limit: int = 30) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT %s", (limit,))
        return cur.fetchall()
