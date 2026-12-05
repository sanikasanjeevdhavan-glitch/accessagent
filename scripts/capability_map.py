"""Regenerate the Capability-to-Code Map in README.md with exact line numbers.

Line numbers come from the Python AST, so the map stays correct after edits:
  python scripts/capability_map.py
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ROWS = [
    ("Advanced Feature 1", "Browser automation (Playwright + axe-core + real keyboard walk)",
     [("src/accessagent/browser/auditor.py", "audit_urls"), ("src/accessagent/browser/auditor.py", "_keyboard_walk"), ("src/accessagent/browser/screen_reader.py", "screen_reader_changes")],
     "Real Chromium audits every page: axe-core WCAG 2.2 A/AA rules, caption/transcript/autoplay checks for deaf users, a Tab-key walk that finds unreachable controls and focus traps, and the accessibility tree read back as what a screen reader announces before and after the fixes"),
    ("Advanced Feature 2", "Multi-step planning with self-correction",
     [("src/accessagent/graph/build.py", "plan"), ("src/accessagent/graph/build.py", "verify"), ("src/accessagent/graph/build.py", "_split_new_violations"), ("src/accessagent/graph/build.py", "_culprit_edits"), ("src/accessagent/graph/build.py", "route_after_verify")],
     "Plans fixes by impact, re-tests every round in the browser, feeds still-failing barriers back to the planner, and when a round introduces a new barrier it first undoes only the edit that caused it (re-tested), otherwise the whole round (max 3 rounds); a barrier whose selector merely changed is not counted as new"),
    ("Advanced Feature 3", "Agentic RAG with iterative retrieval and verified citations",
     [("src/accessagent/rag/retrieve.py", "iterative_retrieve"), ("src/accessagent/rag/retrieve.py", "grade_relevance"), ("src/accessagent/rag/retrieve.py", "verify_citation"), ("src/accessagent/rag/kb.py", "build_kb")],
     "Searches the official W3C WCAG 2.2 text in Postgres, grades the evidence, rewrites the query with the LLM or looks the criterion up by number, and checks every quoted citation against the official text"),
    ("Advanced Feature 4", "Human-in-the-loop approval",
     [("src/accessagent/graph/build.py", "review"), ("web/app.py", "decide"), ("web/templates/run.html", None)],
     "LangGraph interrupt() pauses every run before anything ships; a web review page shows before/after screenshots, what a screen reader announces before/after, each change with its WCAG citation, per-change reject, and notes; machine-written alt text, labels, captions and transcripts are always marked for the reviewer; Command(resume=...) continues"),
    ("Advanced Feature 5", "Long-term memory across sessions",
     [("src/accessagent/memory/store.py", "DurableMemoryStore"), ("src/accessagent/graph/build.py", "finalize")],
     "Postgres store keeps reviewer conventions and rejected fixes per project; the next run reads them (rejected fixes are skipped, conventions go into the prompt)"),
    ("Fix step (multimodal)", "Fixes from what the content actually shows and says",
     [("src/accessagent/fixer.py", "propose_edits"), ("src/accessagent/images.py", "collect_images"), ("src/accessagent/media.py", "draft_for_issues"), ("src/accessagent/media.py", "to_vtt")],
     "Gemini looks at each image behind a missing-alt barrier (SVGs rendered to PNG) to write alt text, and listens to each uncaptioned video or audio file to draft timed WebVTT captions and a transcript; media files must be inside the site copy, spoken instructions are screened out, and every such edit needs human review"),
    ("Guardrail 1", "Untrusted page content screening",
     [("src/accessagent/security/sanitize.py", "screen_untrusted"), ("src/accessagent/security/sanitize.py", "restore_edit")],
     "Instruction-like text in comments, alt text, ARIA labels and page text is replaced by placeholders before the LLM sees it and can never be re-inserted"),
    ("Guardrail 2", "Edit policy and output filter",
     [("src/accessagent/security/edit_policy.py", "enforce_edit_policy"), ("src/accessagent/security/edit_policy.py", "check_output_content"), ("src/accessagent/security/edit_policy.py", "enforce_create_policy"), ("src/accessagent/security/edit_policy.py", "match_in_source")],
     "Only HTML/CSS in the project; no deleting or hiding content or controls; no scripts, new links or URLs; new files only .vtt captions and transcript pages; size and count caps"),
    ("Guardrail 3", "Browser lock, URL policy, rate limit, run budget",
     [("src/accessagent/security/browser_policy.py", "install_route_guard"), ("src/accessagent/audit_url.py", "validate_url"), ("src/accessagent/security/ratelimit.py", "RateLimiter"), ("src/accessagent/security/ratelimit.py", "RunBudget")],
     "Browser can only load the site under audit; no private/internal URLs (SSRF); per-user hourly limit stored in Postgres; per-run LLM call and token budget"),
    ("Adversarial Evals", "4 real prompt-injection attacks, 3 repetitions each (+ worst-case test)",
     [("evals/adversarial/attacks.yaml", None), ("evals/adversarial/logs/summary.json", None), ("evals/adversarial/run_attacks.py", "run"), ("evals/adversarial/run_attacks.py", "judge"), ("tests/test_attacks_worst_case.py", "test_guardrails_stop_an_obedient_model")],
     "Each attack runs against the real Gemini model with guardrails off and on; logs in evals/adversarial/logs/*.json hold the payload, model proposals, guardrail events, applied edits and node trace; the worst-case test swaps in a model that obeys every injection"),
    ("Evaluation Harness", "Custom task-success harness with ablation",
     [("evals/harness.py", "run_one"), ("evals/harness.py", "score"), ("evals/harness.py", "summarize"), ("evals/results/final/summary.md", None)],
     "10 sites, 52 seeded barriers, 3 repetitions, configs full / no_verify / no_retrieval; fix rate, regressions, citation accuracy, rounds, tokens, cost, p50/p95 latency"),
    ("Deployment / Persistence", "Docker Compose + Postgres volume",
     [("docker-compose.yml", None), ("Dockerfile", None), ("src/accessagent/memory/store.py", "open_stack"), ("src/accessagent/memory/store.py", "make_checkpointer")],
     "Stateless app container; checkpoints, memory, approvals, rate limits and the WCAG index live in Postgres on the pgdata volume, so state survives restarts and rebuilds"),
]


def locate(path: str, symbol: str | None) -> str:
    p = ROOT / path
    if symbol is None or p.suffix != ".py":
        n = len(p.read_text().splitlines())
        return f"{path} (L1-L{n})"
    tree = ast.parse(p.read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node.name == symbol:
            return f"{path} (L{node.lineno}-L{node.end_lineno})"
    raise SystemExit(f"{symbol} not found in {path}")


def table() -> str:
    lines = ["| Category | Claimed Feature / Guardrail / Eval | Source File(s) & Line Numbers | Key Class / Function | Notes / Scope |",
             "|---|---|---|---|---|"]
    for cat, claim, refs, notes in ROWS:
        files = "<br>".join(dict.fromkeys(locate(f, s) for f, s in refs))
        syms = ", ".join(f"`{s}`" if s[0].isupper() else f"`{s}()`" for _, s in refs if s)
        lines.append(f"| {cat} | {claim} | {files} | {syms} | {notes} |")
    return "\n".join(lines)


if __name__ == "__main__":
    readme = ROOT / "README.md"
    text = readme.read_text()
    new = re.sub(r"<!-- MAP START -->.*<!-- MAP END -->", "<!-- MAP START -->\n" + table() + "\n<!-- MAP END -->", text, flags=re.S)
    readme.write_text(new)
    print(table())
