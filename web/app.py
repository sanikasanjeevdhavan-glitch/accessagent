"""AccessAgent web app: start runs, review and approve changes, audit any URL.

The approval page is the human-in-the-loop surface: a non-developer sees the
before/after screenshots, each change with its WCAG citation, and approves,
rejects individual changes, or rejects the run. The run's state lives in the
Postgres checkpoint, so this page works the same after a server restart.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from langgraph.types import Command

from accessagent.audit_url import URLPolicyError, run_audit
from accessagent.config import get_settings
from accessagent.graph import runs as runs_db
from accessagent.graph.build import build_graph
from accessagent.llm.client import LLMClient
from accessagent.memory.store import connect, open_stack
from accessagent.rag.kb import build_kb, kb_ready
from accessagent.rag.slugs import SLUGS
from accessagent.security.ratelimit import RateLimitExceeded
from accessagent.ship import open_pull_request

settings = get_settings()
conn, memory, saver = open_stack(settings.database_url)
runs_db.setup(conn)
if not kb_ready(conn):
    build_kb(connect(settings.database_url), settings.wcag_dir, SLUGS)


def llm_factory(budget):
    return LLMClient(budget)


graph = build_graph(settings, conn, memory, saver, llm_factory, shipper=open_pull_request)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
# Cache-busting: the asset URLs change whenever app.css or app.js change, so browsers never use an old copy.
templates.env.globals["asset_v"] = hashlib.sha1(b"".join(
    (Path(__file__).parent / "static" / n).read_bytes() for n in ("app.css", "app.js"))).hexdigest()[:10]

# Times are stored in UTC and shown in DISPLAY_TZ (default: US Pacific), with the zone name.
DISPLAY_TZ = os.getenv("DISPLAY_TZ", "America/Los_Angeles")


def _pacific(dt):
    """US Pacific time without a tz database: DST from 2nd Sunday of March to 1st Sunday of November."""
    y = dt.year
    mar = datetime(y, 3, 8 + (6 - datetime(y, 3, 8).weekday()) % 7, 10, tzinfo=timezone.utc)   # 2 AM PST
    nov = datetime(y, 11, 1 + (6 - datetime(y, 11, 1).weekday()) % 7, 9, tzinfo=timezone.utc)  # 2 AM PDT
    dst = mar <= dt < nov
    return dt.astimezone(timezone(timedelta(hours=-7 if dst else -8), "PDT" if dst else "PST"))


def _local(dt):
    if not getattr(dt, "tzinfo", None):
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        return dt.astimezone(ZoneInfo(DISPLAY_TZ))
    except Exception:  # container without a tz database
        return _pacific(dt) if DISPLAY_TZ == "America/Los_Angeles" else dt.astimezone(timezone.utc)


templates.env.filters["localtime"] = _local
app = FastAPI(title="AccessAgent")
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
_lock = threading.Lock()


def _cfg(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}}


def _run_in_background(fn, *args) -> None:
    def wrapper():
        try:
            fn(*args)
        except Exception as e:  # recorded so the UI can show it
            run_id = args[0] if args and isinstance(args[0], str) else None
            if run_id:
                runs_db.update(conn, run_id, "error", {"error": str(e)})
    threading.Thread(target=wrapper, daemon=True).start()


def _start(run_id: str, project: str, user: str) -> None:
    graph.invoke({"run_id": run_id, "project": project, "user": user}, _cfg(run_id))


def _resume(run_id: str, decision: dict) -> None:
    graph.invoke(Command(resume=decision), _cfg(run_id))


def _snapshot(run_id: str) -> tuple[dict, dict | None]:
    snap = graph.get_state(_cfg(run_id))
    pending = None
    for task in snap.tasks or []:
        for intr in task.interrupts or []:
            pending = intr.value
    return snap.values or {}, pending


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    projects = sorted(p.name for p in settings.sites_dir.iterdir() if p.is_dir())
    return templates.TemplateResponse(request, "home.html", {"projects": projects, "runs": runs_db.recent(conn)})


@app.post("/runs")
def start_run(project: str = Form(...), user: str = Form("reviewer")):
    run_id = uuid.uuid4().hex[:10]
    runs_db.create(conn, run_id, project, user)
    _run_in_background(_start, run_id, project, user)
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@app.get("/runs/{run_id}", response_class=HTMLResponse)
def show_run(request: Request, run_id: str):
    rec = runs_db.get(conn, run_id)
    if not rec:
        raise HTTPException(404, "run not found")
    if rec["mode"] == "audit":
        return RedirectResponse(f"/reports/{run_id}", status_code=303)
    values, pending = _snapshot(run_id)
    if rec["status"] != "awaiting_review":
        pending = None   # a decision was already sent; don't show the form again while it is applied
    return templates.TemplateResponse(request, "run.html", {
        "run": rec, "state": values, "pending": pending, "events": values.get("events", []),
        "final": values.get("final"), "blocked": values.get("blocked", []),
        "retrieval": values.get("retrieval_log", []), "history": values.get("round_history", [])})


@app.post("/runs/{run_id}/decision")
async def decide(request: Request, run_id: str):
    form = await request.form()
    decision = {
        "decision": "approve" if form.get("action") == "approve" else "reject",
        "rejected_edit_ids": form.getlist("reject_edit"),
        "accepted_suggestions": form.getlist("accept_suggestion"),
        "notes": str(form.get("notes", ""))[:400],
        "reviewer": str(form.get("reviewer", "reviewer"))[:40],
    }
    snap = graph.get_state(_cfg(run_id))
    if not any(t.interrupts for t in (snap.tasks or [])):
        raise HTTPException(409, "this run is not waiting for review")
    runs_db.update(conn, run_id, "shipping" if decision["decision"] == "approve" else "running")
    _run_in_background(_resume, run_id, decision)
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@app.get("/runs/{run_id}/status")
def run_status(run_id: str):
    """Small JSON view polled by the run page, so it updates without a manual refresh."""
    rec = runs_db.get(conn, run_id)
    if not rec:
        raise HTTPException(404, "run not found")
    values, pending = ({}, None) if rec["mode"] == "audit" else _snapshot(run_id)
    events = values.get("events", [])
    last = events[-1] if events else {}
    return JSONResponse({"status": rec["status"], "review_ready": pending is not None,
                         "steps": len(events), "last_step": f"{last.get('node', '')}: {last.get('msg', '')}" if last else ""},
                        headers={"Cache-Control": "no-store"})


@app.post("/audit")
def audit(url: str = Form(...), user: str = Form("reviewer")):
    try:
        report = run_audit(url, user, settings, conn, llm_factory)
    except URLPolicyError as e:
        raise HTTPException(400, str(e))
    except RateLimitExceeded as e:
        raise HTTPException(429, str(e))
    return RedirectResponse(f"/reports/{report['run_id']}", status_code=303)


@app.get("/reports/{run_id}", response_class=HTMLResponse)
def report(request: Request, run_id: str):
    path = settings.runs_dir / run_id / "report.json"
    if not path.is_file() or not run_id.startswith("audit-"):
        raise HTTPException(404, "report not found")
    return templates.TemplateResponse(request, "report.html", {"r": json.loads(path.read_text()), "rec": runs_db.get(conn, run_id)})


@app.get("/shots/{run_id}/{name}")
def shot(run_id: str, name: str):
    base = (settings.runs_dir / run_id / "shots").resolve()
    target = (base / name).resolve()
    if base not in target.parents or target.suffix != ".png" or not target.is_file():
        raise HTTPException(404)
    return FileResponse(target)


@app.get("/healthz")
def health():
    return {"ok": True, "llm_provider": settings.llm_provider, "kb_ready": kb_ready(conn)}
