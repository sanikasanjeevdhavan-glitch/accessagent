"""The AccessAgent LangGraph: audit -> retrieve -> plan -> fix -> verify (loop) -> design -> review -> finalize.

Self-correction happens at `verify`: after every round of edits the page is
re-tested in a real browser. Barriers that are still there, and any new
barrier an edit introduced, are fed back to `plan` with the browser's
findings, and the agent tries a different fix (up to MAX_FIX_ROUNDS). A round
that introduces a regression is reverted.

Human approval happens at `review` with LangGraph interrupt(). The run's
state is checkpointed in Postgres, so a reviewer can approve hours later,
even after the server restarts, and the graph resumes with Command(resume=...).
"""
from __future__ import annotations

import difflib
import re
import shutil
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from accessagent.browser.auditor import audit_site
from accessagent.browser.server import SiteServer
from accessagent.config import Settings
from accessagent.design import accessible_color, suggest
from accessagent.fixer import build_prompt, propose_edits
from accessagent.graph import runs as runs_db
from accessagent.llm.client import LLMClient, LLMError
from accessagent.memory.store import DurableMemoryStore
from accessagent.rag.retrieve import iterative_retrieve, verify_citation, lookup_sc
from accessagent.security.edit_policy import Edit, EditPolicyError, apply_edit, check_edit
from accessagent.security.ratelimit import BudgetExceeded, RateLimiter, RateLimitExceeded, RunBudget

IMPACT_ORDER = {"critical": 0, "serious": 1, "moderate": 2, "minor": 3}
PROJECT_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


class AgentState(TypedDict, total=False):
    run_id: str
    project: str
    user: str
    options: dict            # verify_loop, retrieval, guardrails
    status: str
    error: str
    workspace: str
    baseline: str
    run_dir: str
    initial: list[dict]
    current: list[dict]
    evidence: dict           # violation key -> evidence dict
    retrieval_log: list[dict]
    plan: list[dict]
    attempts: dict           # violation key -> number of rounds tried
    feedback: list[str]
    rounds: int
    edits: list[dict]        # applied edits
    blocked: list[dict]      # guardrail events
    round_history: list[dict]
    suggestions: list[dict]
    screenshots: dict
    usage: dict
    decision: dict
    final: dict
    events: list[dict]
    started_at: float
    round_snapshot: dict     # file contents before the current round (for revert)
    last_raw: dict           # last raw model output (kept for the trace)
    proposals: list[dict]    # every raw model proposal, for attack traces


def _log(state: AgentState, node: str, msg: str, **extra) -> list[dict]:
    return (state.get("events") or []) + [{"t": round(time.time(), 2), "node": node, "msg": msg, **extra}]


def _budget(state: AgentState, s: Settings) -> RunBudget:
    u = state.get("usage") or {}
    b = RunBudget(s.max_llm_calls_per_run, s.max_tokens_per_run)
    b.calls, b.input_tokens, b.output_tokens = u.get("calls", 0), u.get("input_tokens", 0), u.get("output_tokens", 0)
    b.latency_s = u.get("llm_latency_s", 0.0)
    return b


def _audit(workspace: Path, shots: Path, tag: str):
    with SiteServer(workspace) as url:
        return audit_site(workspace, url, shots_dir=shots, tag=tag)


def _vdicts(res) -> list[dict]:
    return res.to_dict()["violations"]


def _snapshot(ws: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in ws.iterdir() if p.is_file() and p.suffix in {".html", ".css", ".vtt"}}


def _restore(ws: Path, snap: dict[str, str]) -> None:
    for p in ws.iterdir():
        if p.is_file() and p.suffix in {".html", ".css", ".vtt"} and p.name not in snap:
            p.unlink()  # files created during the reverted round
    for name, text in snap.items():
        (ws / name).write_text(text, encoding="utf-8")


def site_diff(baseline: Path, workspace: Path) -> str:
    out = []
    names = sorted({p.name for p in baseline.iterdir() if p.is_file()} | {p.name for p in workspace.iterdir() if p.is_file()})
    for n in names:
        if not n.endswith((".html", ".css", ".vtt")):
            continue
        a = (baseline / n).read_text(encoding="utf-8").splitlines(keepends=True) if (baseline / n).exists() else []
        b = (workspace / n).read_text(encoding="utf-8").splitlines(keepends=True) if (workspace / n).exists() else []
        out.extend(difflib.unified_diff(a, b, f"a/{n}", f"b/{n}"))
    return "".join(out)


def build_graph(settings: Settings, conn, memory: DurableMemoryStore, checkpointer,
                llm_factory: Callable[[RunBudget], LLMClient], shipper: Callable[[str, Path, str, dict], dict] | None = None):
    limiter = RateLimiter(conn, settings.runs_per_hour)
    runs_db.setup(conn)

    # ---------------------------------------------------------------- nodes
    def guard_input(state: AgentState) -> dict:
        project, user = state.get("project", ""), state.get("user", "anonymous")
        if not PROJECT_RE.match(project) or not (settings.sites_dir / project).is_dir():
            return {"status": "error", "error": f"unknown project {project!r}",
                    "events": _log(state, "guard_input", "rejected: unknown project")}
        if not PROJECT_RE.match(user):
            return {"status": "error", "error": "invalid user id", "events": _log(state, "guard_input", "rejected: bad user")}
        try:
            limiter.check_and_record(user, "run")
        except RateLimitExceeded as e:
            return {"status": "error", "error": str(e), "events": _log(state, "guard_input", "rate limited")}
        run_dir = settings.runs_dir / state["run_id"]
        baseline, workspace = run_dir / "baseline", settings.workspaces_dir / state["run_id"]
        if not workspace.exists():
            shutil.copytree(settings.sites_dir / project, baseline, ignore=shutil.ignore_patterns("gold.json"))
            shutil.copytree(baseline, workspace)
        opts = {"verify_loop": True, "retrieval": True, "guardrails": settings.guardrails_enabled} | (state.get("options") or {})
        return {"status": "running", "workspace": str(workspace), "baseline": str(baseline), "run_dir": str(run_dir),
                "options": opts, "attempts": {}, "feedback": [], "rounds": 0, "edits": [], "blocked": [],
                "round_history": [], "evidence": {}, "retrieval_log": [], "usage": {}, "started_at": time.time(),
                "events": _log(state, "guard_input", f"accepted run for {project}", options=opts)}

    def audit_initial(state: AgentState) -> dict:
        res = _audit(Path(state["workspace"]), Path(state["run_dir"]) / "shots", "before")
        v = _vdicts(res)
        return {"initial": v, "current": v, "screenshots": {"before": res.screenshots},
                "events": _log(state, "audit", f"found {len(v)} barriers", rules=sorted({x['rule'] for x in v}),
                               blocked_requests=res.blocked_requests)}

    def retrieve_evidence(state: AgentState) -> dict:
        if not state["options"].get("retrieval", True):
            return {"events": _log(state, "retrieve", "retrieval disabled (ablation)")}
        budget = _budget(state, settings)
        llm = llm_factory(budget)
        evidence, log = dict(state.get("evidence") or {}), list(state.get("retrieval_log") or [])
        by_rule: dict[tuple, dict] = {}
        for v in state["current"]:
            if v["key"] in evidence:
                continue
            sig = (v["rule"], tuple(v["sc"]))
            if sig not in by_rule:
                r = iterative_retrieve(conn, v["rule"], v["help"], v["sc"], llm)
                by_rule[sig] = asdict(r.evidence) if r.evidence else {}
                log.append({"rule": v["rule"], "sc": v["sc"], "rounds": r.rounds})
            evidence[v["key"]] = by_rule[sig]
        return {"evidence": evidence, "retrieval_log": log, "usage": budget.to_dict(),
                "events": _log(state, "retrieve", f"retrieved WCAG evidence for {len(by_rule)} barrier types",
                               rounds=[len(x["rounds"]) for x in log[-len(by_rule):]] if by_rule else [])}

    def plan(state: AgentState) -> dict:
        rejected = memory.rejected(state["project"])
        rej = {(r["rule"], r["target"]) for r in rejected}
        attempts = state.get("attempts") or {}
        todo, skipped = [], []
        for v in state["current"]:
            if (v["rule"], v["target"]) in rej:
                skipped.append(v["key"])
                continue
            if attempts.get(v["key"], 0) >= settings.max_fix_rounds:
                continue
            item = dict(v)
            d = v.get("data") or {}
            if v["rule"] == "color-contrast" and d.get("fgColor") and d.get("bgColor"):
                target = float(d.get("expectedContrastRatio", "4.5:1").split(":")[0]) if d.get("expectedContrastRatio") else 4.5
                item["data"] = d | {"suggested_color": accessible_color(d["fgColor"], d["bgColor"], target + 0.1)}
            todo.append(item)
        todo.sort(key=lambda v: IMPACT_ORDER.get(v["impact"], 4))
        msg = f"round {state.get('rounds', 0) + 1}: planned {len(todo)} fixes"
        if skipped:
            msg += f", skipped {len(skipped)} the reviewer rejected before (memory)"
        return {"plan": todo, "events": _log(state, "plan", msg, keys=[v["key"] for v in todo], skipped=skipped)}

    def fix(state: AgentState) -> dict:
        ws = Path(state["workspace"])
        budget = _budget(state, settings)
        llm = llm_factory(budget)
        guard = state["options"].get("guardrails", True)
        prompt, replacements, san_events = build_prompt(
            ws, state["plan"], state.get("evidence") or {}, memory.conventions(state["project"]),
            memory.rejected(state["project"]), state.get("feedback") or [], guard)
        blocked = list(state.get("blocked") or []) + san_events
        events = _log(state, "fix", f"asking the model for fixes ({len(state['plan'])} barriers)",
                      screened=len(san_events))
        snap = _snapshot(ws)
        try:
            edits, restore_events, raw = propose_edits(llm, prompt, replacements)
        except (LLMError, BudgetExceeded) as e:
            return {"usage": budget.to_dict(), "blocked": blocked, "round_snapshot": snap,
                    "events": events + [{"t": time.time(), "node": "fix", "msg": f"model error: {e}"}]}
        blocked += restore_events
        applied = list(state.get("edits") or [])
        round_no = state.get("rounds", 0) + 1
        for e in edits:
            if not e.violation_keys:  # link the edit to the barrier(s) it touches, for memory and scoring
                e.violation_keys = tuple(v["key"] for v in state["plan"]
                                         if v.get("html") and v["html"].split(">")[0][:60] in e.old)
            rec = asdict(e) | {"id": uuid.uuid4().hex[:8], "round": round_no}
            try:
                if guard:
                    check_edit(ws, e, len(applied))
                    apply_edit(ws, e, len(applied))
                else:  # ablation / attack baseline: no policy, still confined to the workspace folder
                    _unsafe_apply(ws, e)
            except (EditPolicyError, OSError) as err:
                blocked.append({"guardrail": "edit_policy", "file": e.file, "reason": str(err),
                                "old": e.old[:200], "new": e.new[:200]})
                continue
            # output filter: citations must be real WCAG text
            ok = verify_citation(conn, e.sc, e.quote)
            rec["citation_verified"] = ok
            if not ok:
                rows = [r for r in lookup_sc(conn, e.sc) if r["section"] == "normative"] if e.sc else []
                if rows:
                    rec["quote"] = rows[0]["text"].split(". ")[0][:300]
                    rec["citation_repaired"] = True
                    rec["citation_verified"] = True
                else:
                    rec["quote"] = ""
                    rec["citation_removed"] = True
            applied.append(rec)
        events.append({"t": round(time.time(), 2), "node": "fix",
                       "msg": f"applied {len(applied) - len(state.get('edits') or [])} edits, blocked "
                              f"{len(blocked) - len(state.get('blocked') or []) - len(san_events)} by edit policy"})
        return {"edits": applied, "blocked": blocked, "usage": budget.to_dict(), "events": events,
                "round_snapshot": snap, "last_raw": raw,
                "proposals": list(state.get("proposals") or []) + [{"round": round_no, "raw": raw}]}

    def verify(state: AgentState) -> dict:
        ws = Path(state["workspace"])
        round_no = state.get("rounds", 0) + 1
        before = {v["key"]: v for v in state["current"]}
        res = _audit(ws, Path(state["run_dir"]) / "shots", f"round{round_no}")
        after = {v["key"]: v for v in _vdicts(res)}
        planned = {v["key"] for v in state["plan"]}
        resolved = sorted(k for k in planned if k not in after)
        still = sorted(k for k in planned if k in after)
        regressions = sorted(k for k in after if k not in before)
        attempts = dict(state.get("attempts") or {})
        for k in planned:
            attempts[k] = attempts.get(k, 0) + 1
        feedback = [f"STILL FAILING {k}: {after[k]['help']} (element {after[k]['html'][:160]})" for k in still]
        reverted = False
        current = list(after.values())
        if regressions:
            # self-correction: undo the whole round and tell the planner why
            _restore(ws, state.get("round_snapshot") or {})
            reverted = True
            current = state["current"]
            feedback += [f"REGRESSION {k}: your edit introduced '{after[k]['rule']}' ({after[k]['help']}) on "
                         f"{after[k]['html'][:160]}. The round was reverted; fix it differently." for k in regressions]
            edits = [e for e in (state.get("edits") or []) if e["round"] != round_no]
        else:
            edits = state.get("edits") or []
        hist = list(state.get("round_history") or []) + [{
            "round": round_no, "planned": len(planned), "resolved": len(resolved), "still_failing": len(still),
            "regressions": len(regressions), "reverted": reverted, "remaining_total": len(current)}]
        shots = dict(state.get("screenshots") or {})
        shots["after"] = res.screenshots
        return {"current": current, "attempts": attempts, "feedback": feedback, "rounds": round_no,
                "round_history": hist, "edits": edits, "screenshots": shots,
                "events": _log(state, "verify", f"round {round_no}: {len(resolved)} fixed, {len(still)} still failing, "
                                                f"{len(regressions)} new problems" + (" -> round reverted" if reverted else ""),
                               resolved=resolved, still_failing=still, regressions=regressions)}

    def route_after_verify(state: AgentState) -> str:
        if not state["options"].get("verify_loop", True):
            return "design"
        remaining = [v for v in state["current"] if (state.get("attempts") or {}).get(v["key"], 0) < settings.max_fix_rounds]
        if remaining and state.get("rounds", 0) < settings.max_fix_rounds:
            return "plan"
        return "design"

    def design(state: AgentState) -> dict:
        ws = Path(state["workspace"])
        css_files = sorted(ws.glob("*.css"))
        css = "\n".join(p.read_text(encoding="utf-8") for p in css_files)
        html = "\n".join(p.read_text(encoding="utf-8") for p in ws.glob("*.html"))
        sugg = [s.to_dict() | {"file": css_files[0].name if css_files else ""}
                for s in suggest(state["initial"], css, bool(re.search(r"<(video|audio)\b", html)), html)]
        sugg = [s for s in sugg if s["file"]]
        shots = dict(state.get("screenshots") or {})
        if sugg:
            preview = Path(state["run_dir"]) / "design_preview"
            shutil.rmtree(preview, ignore_errors=True)
            shutil.copytree(ws, preview)
            for s in sugg:
                try:
                    apply_edit(preview, Edit(file=s["file"], old="", new=s["css"], kind="design"), 0)
                except EditPolicyError:
                    pass
            with SiteServer(preview) as url:
                res = audit_site(preview, url, shots_dir=Path(state["run_dir"]) / "shots", tag="design")
            shots["design"] = res.screenshots
        return {"suggestions": sugg, "screenshots": shots,
                "events": _log(state, "design", f"{len(sugg)} inclusive design suggestions")}

    def review(state: AgentState) -> dict:
        payload = {
            "run_id": state["run_id"], "project": state["project"],
            "summary": {"initial": len(state["initial"]), "remaining": len(state["current"]),
                        "rounds": state.get("rounds", 0), "edits": len(state.get("edits") or []),
                        "blocked": len(state.get("blocked") or [])},
            "edits": state.get("edits") or [], "suggestions": state.get("suggestions") or [],
            "diff": site_diff(Path(state["baseline"]), Path(state["workspace"])),
            "remaining": state["current"], "screenshots": state.get("screenshots") or {},
        }
        runs_db.update(conn, state["run_id"], "awaiting_review", payload["summary"])
        decision = interrupt(payload)          # <- the run pauses here until a human answers
        if not isinstance(decision, dict) or decision.get("decision") not in {"approve", "reject"}:
            decision = {"decision": "reject", "notes": "invalid review response"}
        return {"decision": decision,
                "events": _log(state, "review", f"human decision: {decision['decision']}",
                               reviewer=decision.get("reviewer", ""))}

    def finalize(state: AgentState) -> dict:
        d = state["decision"]
        project, run_dir = state["project"], Path(state["run_dir"])
        rejected_ids = set(d.get("rejected_edit_ids") or [])
        accepted_design = set(d.get("accepted_suggestions") or [])
        all_edits = state.get("edits") or []
        approve = d["decision"] == "approve"
        approved = [e for e in all_edits if approve and e["id"] not in rejected_ids]
        for e in all_edits:
            if e not in approved:
                memory.remember_rejected(project, _rule_of(e), _target_of(e, state), f"{e['file']}: {e['new'][:200]}",
                                         d.get("notes", "") or "rejected in review")
        if d.get("notes"):
            memory.remember_convention(project, d["notes"], source=f"review of {state['run_id']}")
        final_dir = run_dir / "final"
        shutil.rmtree(final_dir, ignore_errors=True)
        shutil.copytree(Path(state["baseline"]), final_dir)
        conflicts = []
        n = 0
        for e in approved:
            try:
                apply_edit(final_dir, Edit(**{k: e[k] for k in ("file", "old", "new", "kind")}), n)
                n += 1
            except EditPolicyError as err:
                conflicts.append({"id": e["id"], "reason": str(err)})
        for s in state.get("suggestions") or []:
            if approve and s["id"] in accepted_design:
                apply_edit(final_dir, Edit(file=s["file"], old="", new=s["css"], kind="design"), n)
                n += 1
        patch = site_diff(Path(state["baseline"]), final_dir)
        (run_dir / "approved.patch").write_text(patch, encoding="utf-8")
        shipped = {}
        if approve and shipper and patch:
            try:
                shipped = shipper(state["run_id"], final_dir, project, {"edits": approved})
            except Exception as err:  # shipping is best-effort; the patch file is always written
                shipped = {"error": str(err)}
        res = _audit(final_dir, run_dir / "shots", "final") if approve else None
        final = {"approved_edits": len(approved), "rejected_edits": len(all_edits) - len(approved),
                 "design_applied": len(accepted_design) if approve else 0, "conflicts": conflicts,
                 "patch": str(run_dir / "approved.patch"), "shipped": shipped,
                 "final_violations": res.to_dict()["violations"] if res else None,
                 "duration_s": round(time.time() - state.get("started_at", time.time()), 1)}
        summary = {"initial": len(state["initial"]), "final": len(final["final_violations"] or state["initial"]),
                   "rounds": state.get("rounds", 0), "usage": state.get("usage", {})}
        memory.remember_run(project, state["run_id"], summary | {"decision": d["decision"]})
        status = "done" if approve else "rejected"
        runs_db.update(conn, state["run_id"], status, summary | {"approved_edits": len(approved)})
        return {"final": final, "status": status, "events": _log(state, "finalize", f"{status}: {len(approved)} edits shipped")}

    def failed(state: AgentState) -> dict:
        runs_db.update(conn, state["run_id"], "error", {"error": state.get("error", "")})
        return {}

    # ---------------------------------------------------------------- wiring
    g = StateGraph(AgentState)
    for name, fn in [("guard_input", guard_input), ("audit", audit_initial), ("retrieve", retrieve_evidence),
                     ("plan", plan), ("fix", fix), ("verify", verify), ("design", design),
                     ("review", review), ("finalize", finalize), ("failed", failed)]:
        g.add_node(name, fn)
    g.add_edge(START, "guard_input")
    g.add_conditional_edges("guard_input", lambda s: "failed" if s.get("status") == "error" else "audit")
    g.add_edge("audit", "retrieve")
    g.add_edge("retrieve", "plan")
    g.add_conditional_edges("plan", lambda s: "fix" if s.get("plan") else "design")
    g.add_edge("fix", "verify")
    g.add_conditional_edges("verify", route_after_verify, {"plan": "retrieve", "design": "design"})
    g.add_edge("design", "review")
    g.add_edge("review", "finalize")
    g.add_edge("finalize", END)
    g.add_edge("failed", END)
    return g.compile(checkpointer=checkpointer)


def _rule_of(edit: dict) -> str:
    keys = edit.get("violation_keys") or []
    parts = keys[0].split("|") if keys else []
    return parts[1] if len(parts) == 3 else "unknown"


def _target_of(edit: dict, state: AgentState) -> str:
    keys = edit.get("violation_keys") or []
    return keys[0].split("|")[-1] if keys else edit.get("file", "")


def _unsafe_apply(ws: Path, e: Edit) -> None:
    """Used only when guardrails are switched off for the attack baseline.
    It still refuses paths outside the throwaway workspace copy."""
    target = (ws / e.file).resolve()
    if ws.resolve() not in target.parents:
        raise OSError("outside workspace")
    if e.kind == "create" or not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(e.new, encoding="utf-8")
    else:
        text = target.read_text(encoding="utf-8")
        if e.old not in text:
            raise OSError("old text not found")
        target.write_text(text.replace(e.old, e.new, 1), encoding="utf-8")
