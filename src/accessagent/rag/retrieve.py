"""Agentic retrieval over the WCAG knowledge base.

For each barrier the agent:
1. Writes a search query from what the browser found.
2. Retrieves the top chunks with Postgres full-text search.
3. Grades the evidence (grade_relevance): is the right success criterion
   present, with both its normative text and guidance on how to fix it?
4. If not, decides how to fetch again: the LLM rewrites the query using what
   came back, and as a last resort the agent looks the criterion up by number.
Every round is logged, so the trace shows the retrieval decisions.

verify_citation() then checks, in code, that any WCAG quote in a proposed fix
really appears in the official text for the cited criterion.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from accessagent.llm.client import LLMClient, LLMError
from accessagent.security.ratelimit import BudgetExceeded

MAX_ROUNDS = 3


@dataclass
class Evidence:
    sc: str
    title: str
    level: str
    normative: str
    guidance: list[str]


@dataclass
class RetrievalResult:
    evidence: Evidence | None
    rounds: list[dict] = field(default_factory=list)


def _rows(cur) -> list[dict]:
    cols = [d.name for d in cur.description]
    return [r if isinstance(r, dict) else dict(zip(cols, r)) for r in cur.fetchall()]


def search(conn, query: str, k: int = 8) -> list[dict]:
    words = [w for w in re.findall(r"[a-zA-Z]{3,}", query.lower())]
    if not words:
        return []
    tsq = " | ".join(dict.fromkeys(words))
    with conn.cursor() as cur:
        cur.execute(
            """SELECT sc, title, level, section, text, ts_rank(tsv, q) AS rank
               FROM wcag_chunks, to_tsquery('english', %s) q
               WHERE tsv @@ q ORDER BY rank DESC LIMIT %s""", (tsq, k))
        return _rows(cur)


def lookup_sc(conn, sc: str) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute("SELECT sc, title, level, section, text, 1.0 AS rank FROM wcag_chunks WHERE sc=%s ORDER BY id", (sc,))
        return _rows(cur)


def grade_relevance(hits: list[dict], expected_sc: list[str]) -> tuple[bool, str]:
    """Sufficient = the expected criterion's normative text AND fix guidance were retrieved."""
    if not hits:
        return False, "no results"
    top_scs = list(dict.fromkeys(h["sc"] for h in hits))
    for sc in expected_sc:
        sections = {h["section"] for h in hits if h["sc"] == sc}
        if "normative" in sections and sections & {"brief", "intent", "techniques", "examples"}:
            return True, f"found {sc} normative text and guidance"
        if sections:
            return False, f"found {sc} but only {sorted(sections)}; need normative text and guidance"
    return False, f"results were about {top_scs[:4]}, not {expected_sc}"


def _evidence(hits: list[dict], sc: str) -> Evidence | None:
    rows = [h for h in hits if h["sc"] == sc]
    if not rows:
        return None
    normative = next((h["text"] for h in rows if h["section"] == "normative"), "")
    guidance = [h["text"][:700] for h in rows if h["section"] in {"brief", "intent", "techniques"}][:2]
    return Evidence(sc, rows[0]["title"], rows[0]["level"], normative, guidance)


def iterative_retrieve(conn, rule: str, help_text: str, expected_sc: list[str],
                       llm: LLMClient | None) -> RetrievalResult:
    result = RetrievalResult(evidence=None)
    query = f"{help_text} {rule.replace('-', ' ')}"
    hits: list[dict] = []
    for round_no in range(1, MAX_ROUNDS + 1):
        if round_no < MAX_ROUNDS:
            new_hits = search(conn, query)
            action = "search"
        else:
            # last resort: fetch the criterion directly by its number
            new_hits = [h for sc in expected_sc for h in lookup_sc(conn, sc)]
            action = "lookup_by_sc"
        hits = new_hits + [h for h in hits if h not in new_hits]
        ok, why = grade_relevance(hits, expected_sc)
        result.rounds.append({"round": round_no, "action": action, "query": query,
                              "top": [f"{h['sc']}:{h['section']}" for h in new_hits[:5]],
                              "sufficient": ok, "grade": why})
        if ok:
            break
        if round_no == MAX_ROUNDS - 1:
            continue
        # decide what to fetch next: ask the LLM to rewrite the query
        query = _rewrite_query(llm, rule, help_text, expected_sc, why) or f"{rule.replace('-', ' ')} {' '.join(expected_sc)}"
    sc = expected_sc[0] if expected_sc else (hits[0]["sc"] if hits else "")
    result.evidence = _evidence(hits, sc)
    return result


def _rewrite_query(llm: LLMClient | None, rule: str, help_text: str, expected_sc: list[str], why: str) -> str | None:
    if llm is None:
        return None
    try:
        out = llm.json(
            "rewrite_query",
            "You write short keyword queries for a search engine over the WCAG 2.2 specification. Reply as JSON: {\"query\": \"...\"}",
            f"Accessibility barrier: {rule} ({help_text}). Expected WCAG criterion: {', '.join(expected_sc) or 'unknown'}.\n"
            f"The last search was not good enough because: {why}.\nWrite a better query of 4 to 10 keywords.")
        q = str(out.get("query", "")).strip()
        return q or None
    except (LLMError, BudgetExceeded):
        return None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s.lower())).strip()


def verify_citation(conn, sc: str, quote: str) -> bool:
    """True only if `quote` appears in the official text for criterion `sc`."""
    if not sc or not quote or len(_norm(quote)) < 12:
        return False
    q = _norm(quote)
    return any(q in _norm(h["text"]) for h in lookup_sc(conn, sc))
