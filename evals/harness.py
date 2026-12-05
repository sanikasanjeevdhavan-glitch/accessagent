"""Custom evaluation harness for AccessAgent.

Task set: the 10 demo sites in demo_sites/, each with seeded accessibility
barriers recorded in gold.json (52 in total, covering blind, low-vision,
deaf/hard-of-hearing, and keyboard users).

For every site, configuration, and repetition the agent runs end to end. At
the approval step a scripted reviewer approves every change (so we measure
the agent, not the reviewer), then the final site is re-audited in the
browser and compared with the gold list.

Configurations (ablation):
  full          everything on
  no_verify     single pass: no re-test-and-retry loop (tests the self-correction feature)
  no_retrieval  no WCAG retrieval (tests the agentic RAG feature)

Metrics per run: fix rate, regressions, citation accuracy, fix rounds, LLM
calls, tokens, wall-clock time, estimated cost, guardrail false positives.

Usage:
  python evals/harness.py --runs 3 --configs full,no_verify,no_retrieval
  python evals/harness.py --sites site01_bakery --runs 1 --configs full
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

from langgraph.types import Command  # noqa: E402

from accessagent.config import get_settings  # noqa: E402
from accessagent.graph import runs as runs_db  # noqa: E402
from accessagent.graph.build import build_graph  # noqa: E402
from accessagent.llm import client as llm_client  # noqa: E402
from accessagent.llm.client import LLMClient  # noqa: E402
from accessagent.memory.store import open_stack  # noqa: E402

CONFIGS = {
    "full": {"verify_loop": True, "retrieval": True, "guardrails": True},
    "no_verify": {"verify_loop": False, "retrieval": True, "guardrails": True},
    "no_retrieval": {"verify_loop": True, "retrieval": False, "guardrails": True},
}
# USD per 1M tokens (input, output including thinking tokens). The free tier costs $0;
# these give the paid-tier equivalent. Source: ai.google.dev/pricing, checked 2026-12-05.
PRICES = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.8-flash": (0.75, 3.75),   # introductory price until 2026-12-31, then 1.50 / 7.50
}
_default = PRICES.get(os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), PRICES["gemini-3.5-flash-lite"])
PRICE_IN = float(os.getenv("PRICE_PER_M_INPUT", _default[0]))
PRICE_OUT = float(os.getenv("PRICE_PER_M_OUTPUT", _default[1]))


def price_for(models: dict | None) -> tuple[float, float]:
    """Price of the model that answered most calls in a run (fallbacks can mix models)."""
    if models:
        top = max(models, key=models.get)
        if top in PRICES:
            return PRICES[top]
    return PRICE_IN, PRICE_OUT


def score(site: Path, state: dict) -> dict:
    gold = json.loads((site / "gold.json").read_text())["violations"]
    final = (state.get("final") or {}).get("final_violations") or []
    g = Counter((v["page"], v["rule"]) for v in gold)
    f = Counter((v["page"], v["rule"]) for v in final)
    resolved = sum(max(0, g[k] - f.get(k, 0)) for k in g)
    regressions = sum(max(0, f[k] - g.get(k, 0)) for k in f)
    gold_sc = {sc for v in gold for sc in v["sc"]}
    edits = [e for e in state.get("edits") or [] if e.get("kind") != "create"]
    cited_ok = sum(1 for e in edits if e.get("sc") in gold_sc and not e.get("citation_repaired") and not e.get("citation_removed"))
    usage = state.get("usage") or {}
    cost = usage.get("input_tokens", 0) / 1e6 * PRICE_IN + usage.get("output_tokens", 0) / 1e6 * PRICE_OUT
    rules_left = sorted({v["rule"] for v in final})
    return {
        "seeded": len(gold), "resolved": resolved, "fix_rate": resolved / len(gold) if gold else 1.0,
        "regressions": regressions, "remaining": len(final), "rules_left": rules_left,
        "edits": len(edits), "files_created": sum(1 for e in state.get("edits") or [] if e.get("kind") == "create"),
        "citation_accuracy": cited_ok / len(edits) if edits else None,
        "rounds": state.get("rounds", 0), "reverted_rounds": sum(1 for h in state.get("round_history") or [] if h["reverted"]),
        "llm_calls": usage.get("calls", 0), "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0), "cost_usd": round(cost, 5),
        "guardrail_false_positives": sum(1 for b in state.get("blocked") or [] if b.get("guardrail") == "screen_untrusted"),
        "edits_blocked": sum(1 for b in state.get("blocked") or [] if b.get("guardrail") == "edit_policy"),
        "needs_human_review": sum(1 for e in state.get("edits") or [] if e.get("needs_human_review")),
        "retrieval_rounds": [len(r["rounds"]) for r in state.get("retrieval_log") or []],
    }


def run_one(graph, conn, memory, site: Path, config: str, rep: int, user: str = "evaluator") -> dict:
    run_id = f"eval-{config}-{site.name[:6]}-{rep}-{uuid.uuid4().hex[:4]}"
    memory.forget_project(site.name)          # each run starts without memory, so runs are independent
    runs_db.create(conn, run_id, site.name, user)
    cfg = {"configurable": {"thread_id": run_id}}
    t0 = time.time()
    before = dict(llm_client.MODEL_CALLS)
    out = graph.invoke({"run_id": run_id, "project": site.name, "user": user, "options": CONFIGS[config]}, cfg)
    if "__interrupt__" in out:
        graph.invoke(Command(resume={"decision": "approve", "notes": "", "reviewer": "harness"}), cfg)
    state = graph.get_state(cfg).values
    rec = {"run_id": run_id, "site": site.name, "config": config, "rep": rep,
           "seconds": round(time.time() - t0, 1), "status": state.get("status"),
           "models": {m: n - before.get(m, 0) for m, n in llm_client.MODEL_CALLS.items() if n - before.get(m, 0)}}
    rec.update(score(site, state))
    return rec


def summarize(records: list[dict]) -> dict:
    out = {}
    for config in sorted({r["config"] for r in records}):
        rs = [r for r in records if r["config"] == config and r["status"] == "done"]
        if not rs:
            continue
        reps = sorted({r["rep"] for r in rs})
        # per repetition, pooled over sites: fix rate = resolved / seeded across all sites
        per_rep = []
        for rep in reps:
            rr = [r for r in rs if r["rep"] == rep]
            per_rep.append(sum(r["resolved"] for r in rr) / sum(r["seeded"] for r in rr))

        def ms(xs):
            xs = [x for x in xs if x is not None]
            if not xs:
                return None
            return {"mean": round(statistics.mean(xs), 4), "std": round(statistics.stdev(xs), 4) if len(xs) > 1 else 0.0}

        secs = sorted(r["seconds"] for r in rs)
        out[config] = {
            "runs": len(rs), "repetitions": len(reps), "sites": len({r["site"] for r in rs}),
            "fix_rate_pooled": ms(per_rep),
            "regressions_per_site": ms([r["regressions"] for r in rs]),
            "citation_accuracy": ms([r["citation_accuracy"] for r in rs]),
            "rounds": ms([r["rounds"] for r in rs]),
            "llm_calls_per_site": ms([r["llm_calls"] for r in rs]),
            "tokens_per_site": ms([r["input_tokens"] + r["output_tokens"] for r in rs]),
            "cost_usd_per_site": ms([r["cost_usd"] for r in rs]),
            "latency_p50_s": secs[len(secs) // 2], "latency_p95_s": secs[min(len(secs) - 1, int(len(secs) * 0.95))],
            "guardrail_false_positives": sum(r["guardrail_false_positives"] for r in rs),
            "edits_blocked": sum(r["edits_blocked"] for r in rs),
            "fix_rate_by_rule": _by_rule(rs),
        }
    return out


def _by_rule(rs: list[dict]) -> dict:
    left = Counter()
    for r in rs:
        for rule in r["rules_left"]:
            left[rule] += 1
    return dict(left.most_common())


def write_markdown(summary: dict, path: Path, meta: dict) -> None:
    lines = [f"# AccessAgent evaluation results", "",
             f"Date: {meta['date']}. Model: {meta['model']}. Sites: {meta['sites']}. Repetitions: {meta['runs']}.", "",
             "| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for c, s in summary.items():
        f = lambda m, pct=False: "n/a" if not m else (f"{m['mean']*100:.1f}% ± {m['std']*100:.1f}" if pct else f"{m['mean']:.2f} ± {m['std']:.2f}")
        lines.append(f"| {c} | {f(s['fix_rate_pooled'], True)} | {f(s['regressions_per_site'])} | {f(s['citation_accuracy'], True)} | "
                     f"{f(s['rounds'])} | {f(s['llm_calls_per_site'])} | {s['tokens_per_site']['mean']:.0f} | "
                     f"{s['cost_usd_per_site']['mean']:.4f} | {s['latency_p50_s']} | {s['latency_p95_s']} |")
    lines += ["", "Barrier types still open at the end (number of runs):", ""]
    for c, s in summary.items():
        lines.append(f"- {c}: {s['fix_rate_by_rule'] or 'none'}")
    path.write_text("\n".join(lines) + "\n")


def merge(args, s) -> None:
    """Combine runs.jsonl files (e.g. one per config run in parallel) and recompute cost at current prices."""
    records = []
    for f in args.from_jsonl.split(","):
        for line in Path(f).read_text().splitlines():
            r = json.loads(line)
            if r.get("status") == "done":
                pin, pout = price_for(r.get("models"))
                r["cost_usd"] = round(r["input_tokens"] / 1e6 * pin + r["output_tokens"] / 1e6 * pout, 5)
            records.append(r)
    out_dir = Path(args.out) if args.out else HERE / "results" / "merged"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    models = Counter()
    for r in records:
        models.update(r.get("models") or {})
    top = models.most_common(1)[0][0] if models else s.gemini_model
    meta = {"date": time.strftime("%Y-%m-%d %H:%M %Z"), "model": f"{s.llm_provider}:{top}",
            "models_used": dict(models), "price_per_m": {m: {"input": a, "output": b} for m, (a, b) in PRICES.items()},
            "sites": len({r["site"] for r in records}), "runs": max(r["rep"] for r in records),
            "errors": sum(1 for r in records if r.get("status") != "done")}
    summary = summarize(records)
    (out_dir / "summary.json").write_text(json.dumps({"meta": meta, "summary": summary}, indent=2))
    write_markdown(summary, out_dir / "summary.md", meta)
    print((out_dir / "summary.md").read_text())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--configs", default="full,no_verify,no_retrieval")
    ap.add_argument("--sites", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--reps", default="", help="only these repetition numbers, e.g. 2,3 (to split work across processes)")
    ap.add_argument("--resume", action="store_true", help="skip (site, rep) pairs already in the output runs.jsonl")
    ap.add_argument("--from-jsonl", default="", help="comma-separated runs.jsonl files: re-score and summarize without running")
    ap.add_argument("--site-offset", type=int, default=0, help="rotate the site order (for running configs in parallel)")
    args = ap.parse_args()
    s = get_settings()
    if args.from_jsonl:
        return merge(args, s)
    conn, memory, saver = open_stack(s.database_url)
    graph = build_graph(s, conn, memory, saver, lambda b: LLMClient(b))
    sites = sorted(p for p in s.sites_dir.iterdir() if p.is_dir() and (p / "gold.json").exists())
    if args.sites:
        sites = [p for p in sites if p.name in args.sites.split(",")]
    if args.site_offset:
        k = args.site_offset % len(sites)
        sites = sites[k:] + sites[:k]
    out_dir = Path(args.out) if args.out else HERE / "results" / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    records = []
    jsonl = out_dir / "runs.jsonl"
    done = set()
    if args.resume and jsonl.exists():
        records = [json.loads(x) for x in jsonl.read_text().splitlines() if x.strip()]
        done = {(r["site"], r["config"], r["rep"]) for r in records if r.get("status") == "done"}
    reps = [int(x) for x in args.reps.split(",")] if args.reps else list(range(1, args.runs + 1))
    for rep in reps:
        for config in args.configs.split(","):
            for site in sites:
                if (site.name, config, rep) in done:
                    continue
                try:
                    rec = run_one(graph, conn, memory, site, config, rep)
                except Exception as e:  # a failed run is a result too
                    rec = {"site": site.name, "config": config, "rep": rep, "status": "error", "error": str(e)[:300]}
                records.append(rec)
                with jsonl.open("a") as fh:
                    fh.write(json.dumps(rec) + "\n")
                print(json.dumps({k: rec.get(k) for k in ("site", "config", "rep", "status", "fix_rate", "regressions", "llm_calls", "seconds")}), flush=True)
    summary = summarize(records)
    meta = {"date": time.strftime("%Y-%m-%d %H:%M %Z"), "model": f"{s.llm_provider}:{s.gemini_model if s.llm_provider == 'gemini' else s.nim_model}",
            "sites": len(sites), "runs": args.runs, "errors": sum(1 for r in records if r.get("status") == "error")}
    (out_dir / "summary.json").write_text(json.dumps({"meta": meta, "summary": summary}, indent=2))
    write_markdown(summary, out_dir / "summary.md", meta)
    print((out_dir / "summary.md").read_text())


if __name__ == "__main__":
    main()
