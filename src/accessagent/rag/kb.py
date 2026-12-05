"""WCAG 2.2 knowledge base stored in Postgres with full-text search.

The corpus is the official W3C WCAG 2.2 source (success-criterion text plus
the "Understanding" documents), downloaded by scripts/fetch_wcag.py. Each
section of each document becomes one chunk, tagged with its success
criterion number, level, and section (normative / brief / intent / benefits /
examples / techniques). Postgres stores the chunks and a tsvector index, so
the knowledge base persists with the rest of the agent's state.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup

# Slugs in WCAG numbering order; the counts per guideline give each its number.
_GUIDELINE_SIZES = [("1.1", 1), ("1.2", 9), ("1.3", 6), ("1.4", 13), ("2.1", 4), ("2.2", 6),
                    ("2.3", 3), ("2.4", 13), ("2.5", 8), ("3.1", 6), ("3.2", 6), ("3.3", 9), ("4.1", 3)]


def sc_numbers(slugs: list[str]) -> dict[str, str]:
    numbers = [f"{g}.{i}" for g, n in _GUIDELINE_SIZES for i in range(1, n + 1)]
    assert len(numbers) == len(slugs), (len(numbers), len(slugs))
    return dict(zip(slugs, numbers))


@dataclass
class Chunk:
    sc: str
    slug: str
    title: str
    level: str
    section: str
    text: str


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def load_chunks(wcag_dir: Path, slugs: list[str]) -> list[Chunk]:
    numbers = sc_numbers(slugs)
    chunks: list[Chunk] = []
    for slug in slugs:
        sc_file = wcag_dir / f"{slug}.sc.html"
        und_file = wcag_dir / f"{slug}.understanding.html"
        if not sc_file.exists():
            continue
        sc_soup = BeautifulSoup(sc_file.read_text(encoding="utf-8"), "html.parser")
        title = _clean(sc_soup.find("h4").get_text()) if sc_soup.find("h4") else slug
        lvl_el = sc_soup.find(class_="conformance-level")
        level = _clean(lvl_el.get_text()) if lvl_el else ""
        for el in sc_soup.select("h4, .conformance-level, .change"):
            el.decompose()
        chunks.append(Chunk(numbers[slug], slug, title, level, "normative", _clean(sc_soup.get_text(" "))))
        if und_file.exists():
            u = BeautifulSoup(und_file.read_text(encoding="utf-8"), "html.parser")
            for sec in u.find_all("section", recursive=True):
                sid = sec.get("id") or ""
                if sec.find_parent("section") is not None:
                    continue  # only top-level sections; nested text is included in the parent
                text = _clean(sec.get_text(" "))
                if len(text) < 40:
                    continue
                section = "techniques" if "technique" in sid else (sid or "other")
                # keep chunks small enough to quote: split long sections at ~1500 chars
                for i in range(0, len(text), 1500):
                    chunks.append(Chunk(numbers[slug], slug, title, level, section, text[i:i + 1500]))
    return chunks


SCHEMA = """
CREATE TABLE IF NOT EXISTS wcag_chunks (
    id SERIAL PRIMARY KEY,
    sc TEXT NOT NULL,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    level TEXT NOT NULL,
    section TEXT NOT NULL,
    text TEXT NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', title), 'A') ||
        setweight(to_tsvector('english', text), 'B')) STORED
);
CREATE INDEX IF NOT EXISTS wcag_chunks_tsv ON wcag_chunks USING GIN (tsv);
CREATE INDEX IF NOT EXISTS wcag_chunks_sc ON wcag_chunks (sc);
"""


def build_kb(conn, wcag_dir: Path, slugs: list[str]) -> int:
    chunks = load_chunks(wcag_dir, slugs)
    with conn.cursor() as cur:
        cur.execute(SCHEMA, prepare=False)
        cur.execute("TRUNCATE wcag_chunks")
        cur.executemany(
            "INSERT INTO wcag_chunks (sc, slug, title, level, section, text) VALUES (%s,%s,%s,%s,%s,%s)",
            [(c.sc, c.slug, c.title, c.level, c.section, c.text) for c in chunks])
    conn.commit()
    return len(chunks)


def kb_ready(conn) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('wcag_chunks') IS NOT NULL AS ok")
        row = cur.fetchone()
        if not (row["ok"] if isinstance(row, dict) else row[0]):
            return False
        cur.execute("SELECT count(*) AS n FROM wcag_chunks")
        row = cur.fetchone()
        return (row["n"] if isinstance(row, dict) else row[0]) > 0
