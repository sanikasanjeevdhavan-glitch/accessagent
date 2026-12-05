"""Durable long-term memory and graph checkpoints, both in Postgres.

Nothing the agent needs to remember lives in process memory:
- LangGraph checkpoints (PostgresSaver) hold every run's state, so a run that
  is waiting for approval survives a container restart or redeploy and can
  be resumed later.
- DurableMemoryStore (LangGraph PostgresStore) holds what the agent learns
  about each project across sessions: the reviewer's conventions and the
  fixes the reviewer rejected. The fixer reads these before proposing edits.

Memory is typed and only written through this class. It is shown to the LLM
as project preferences; it never changes guardrails, which are code.
"""
from __future__ import annotations

import time
import uuid

import psycopg
from psycopg.rows import dict_row
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.store.postgres import PostgresStore

from accessagent.security.sanitize import looks_like_injection


def connect(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url, autocommit=True, prepare_threshold=0, row_factory=dict_row)


def make_checkpointer(conn: psycopg.Connection) -> PostgresSaver:
    saver = PostgresSaver(conn)
    saver.setup()
    return saver


class DurableMemoryStore:
    MAX_ITEMS = 50

    def __init__(self, conn: psycopg.Connection):
        self.store = PostgresStore(conn)
        self.store.setup()

    @staticmethod
    def _ns(project: str, kind: str) -> tuple[str, ...]:
        return ("project", project, kind)

    def remember_convention(self, project: str, text: str, source: str) -> bool:
        """Store a reviewer convention. Instruction-like text is refused."""
        text = text.strip()[:400]
        if not text or looks_like_injection(text):
            return False
        self.store.put(self._ns(project, "conventions"), uuid.uuid4().hex,
                       {"text": text, "source": source, "at": time.time()})
        return True

    def conventions(self, project: str) -> list[str]:
        items = self.store.search(self._ns(project, "conventions"), limit=self.MAX_ITEMS)
        return [i.value["text"] for i in sorted(items, key=lambda i: i.value.get("at", 0))]

    def remember_rejected(self, project: str, rule: str, target: str, summary: str, reason: str) -> None:
        self.store.put(self._ns(project, "rejected"), uuid.uuid4().hex,
                       {"rule": rule, "target": target, "summary": summary[:300],
                        "reason": reason[:300], "at": time.time()})

    def rejected(self, project: str) -> list[dict]:
        items = self.store.search(self._ns(project, "rejected"), limit=self.MAX_ITEMS)
        return [i.value for i in items]

    def remember_run(self, project: str, run_id: str, summary: dict) -> None:
        self.store.put(self._ns(project, "runs"), run_id, summary | {"at": time.time()})

    def runs(self, project: str) -> list[dict]:
        return [i.value for i in self.store.search(self._ns(project, "runs"), limit=self.MAX_ITEMS)]

    def forget_project(self, project: str) -> None:
        for kind in ("conventions", "rejected", "runs"):
            for item in self.store.search(self._ns(project, kind), limit=1000):
                self.store.delete(self._ns(project, kind), item.key)


def open_stack(database_url: str):
    """Open separate connections for app queries, the checkpointer, and the memory
    store (the LangGraph savers may use pipeline mode on their connection)."""
    app = connect(database_url)
    saver = make_checkpointer(connect(database_url))
    memory = DurableMemoryStore(connect(database_url))
    return app, memory, saver
