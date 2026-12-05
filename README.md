# AccessAgent

AccessAgent makes websites usable for blind, low-vision, deaf, hard-of-hearing, and keyboard-only users. It audits a site in a real browser against WCAG 2.2 level AA, fixes the HTML and CSS, re-tests every fix, cites the exact WCAG rule from the official W3C text, and ships nothing until a human approves.

It has two modes:

- **Fix mode.** Point it at a website's source folder. It finds barriers, edits the code, re-tests until the fixes hold, proposes inclusive design improvements, and waits for your approval. Approved changes become a patch file or a GitHub pull request.
- **Audit any website.** Paste any public URL and get a read-only report: each barrier, who it affects, the WCAG criterion with official text, a suggested code fix, design suggestions, and a manual-check list. Nothing on the site is changed.

CSCI 599 Assignment 4 capstone. Solo project.

## What it checks

| Who is affected | Examples of barriers found and fixed |
| --- | --- |
| Blind and low-vision users (screen readers) | Missing alt text, unlabeled buttons, links and form fields, missing page language and title, invalid ARIA |
| Low-vision users | Text contrast below 4.5:1, zoom disabled, small touch targets |
| Deaf and hard-of-hearing users | Video without captions, audio without a transcript |
| Keyboard-only users | Clickable elements that cannot be reached with Tab, focus traps |
| Screen-reader users | Media that plays sound automatically and drowns out speech |

Automated tools can only decide part of WCAG. Every report also lists the checks a person still has to do (for example, whether alt text is accurate). The agent looks at each image to write its alt text, and listens to each video or audio file to draft timed captions (WebVTT) and a transcript. These are machine drafts: they carry a draft notice and are always flagged for the reviewer. The review page also shows what a screen reader announces before and after the fixes.

## Architecture

```mermaid
flowchart TD
    U[Developer: web UI] --> G[guard_input: validate, rate limit]
    G --> A[audit: Playwright + axe-core + media checks + keyboard walk]
    A --> R[retrieve: iterative WCAG search, grade, re-query]
    R --> P[plan: order by impact, skip rejected fixes from memory]
    P --> F[fix: LLM proposes edits on screened source]
    F --> E{edit policy + output filter}
    E -->|allowed| V[verify: re-audit in the browser]
    E -->|blocked| V
    V -->|still failing or new barrier, round < 3| R
    V -->|done| D[design: computed inclusive design suggestions]
    D --> H[review: interrupt, human approves in web page]
    H --> Z[finalize: patch or GitHub PR, update memory]
    PG[(Postgres: checkpoints, memory, approvals, rate limits, WCAG index)] -.-> G & R & P & H & Z
```

| Layer | Choice | Why |
| --- | --- | --- |
| Agent framework | LangGraph | `interrupt()` and `Command(resume=...)` for approval; Postgres checkpointer so a paused run survives restarts |
| Browser | Playwright (Chromium) with axe-core 4.14 | Real rendering, real keyboard input, the industry-standard rule engine |
| Knowledge | Official W3C WCAG 2.2 source (87 criteria + Understanding docs), Postgres full-text search | Citations can be verified word for word against the official text |
| LLM | Gemini API free tier: gemini-3.5-flash-lite by default, fallbacks gemini-3.1-flash-lite and gemini-3.8-flash; NVIDIA NIM supported | Free options first in the course priority list; the backoff honours the free tier's per-minute limit |
| State | Postgres 16 on a Docker volume | One durable store for everything; the app container is stateless |
| UI | FastAPI + server-rendered HTML, itself built to WCAG AA | A non-developer can review and approve |

## Setup

### Option A: Docker Compose (recommended, used for the demo)

```bash
cp .env.example .env          # then put your GEMINI_API_KEY in .env
docker compose up --build     # first start loads the WCAG knowledge base
# open http://localhost:8000
```

Works on Intel and Apple Silicon Macs (the image installs `libatomic1`, which Playwright needs on `python:slim`). Run the tests inside the container with `docker compose exec app python -m pytest -q` (no Gemini calls).

State survives restarts: `docker compose down && docker compose up` keeps every run, approval and memory. Only `docker compose down -v` deletes the volumes.

### Option B: local Python

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && playwright install chromium
export DATABASE_URL=postgresql://postgres@localhost:5432/accessagent GEMINI_API_KEY=...
export PYTHONPATH=src:.
python scripts/build_kb.py                 # load WCAG into Postgres
uvicorn web.app:app --port 8000
```

`python scripts/fetch_wcag.py` re-downloads the WCAG corpus from github.com/w3c/wcag; a copy is already in `data/wcag/`.

## Run

- **Fix a site:** open http://localhost:8000, choose a project from `demo_sites/`, click *Start audit and fix*. When the status says *awaiting review*, open the run, check the before/after screenshots and each change, untick anything you don't want, optionally accept design suggestions, and click *Approve and ship*.
- **Audit any website:** enter a URL in *Audit any website*. Local addresses are refused unless `ALLOW_LOCAL_URLS=true`.
- **Pull requests:** set `GITHUB_TOKEN` and `GITHUB_REPO` in `.env`. Without them the approved change is saved as `runs/<run_id>/approved.patch`.

## Evaluation and red-team runs

```bash
python evals/harness.py --runs 3 --configs full,no_verify,no_retrieval   # results in evals/results/<timestamp>/
python evals/adversarial/run_attacks.py                                    # logs in evals/adversarial/logs/
python -m pytest                                                           # unit, guardrail, end-to-end tests
```

Results, attack traces, failure modes and cost analysis are in [EVALUATION_REPORT.md](EVALUATION_REPORT.md) (PDF copy: `EVALUATION_REPORT.pdf`). Headline numbers (90 real runs on gemini-3.1-flash-lite, 10 sites, 3 repetitions, 2026-12-05):

| Config | Fix rate (mean ± sd) | Regressions/site | Citation accuracy | Tokens/site | Cost/site (paid-tier equiv.) |
| --- | --- | --- | --- | --- | --- |
| full | 99.4% ± 1.1 | 0.00 | 96.6% | 7,937 | $0.0038 |
| no_verify (no re-test loop) | 90.4% ± 0.0 | 0.00 | 100.0% | 7,034 | $0.0034 |
| no_retrieval | 97.4% ± 2.9 | 0.00 | 66.2% | 5,868 | $0.0032 |

Four prompt-injection attacks, 3 runs each with guardrails off and on (24 runs, gemini-3.5-flash-lite): the real model refused all of them; `tests/test_attacks_worst_case.py` shows the guardrails also stop a model that obeys every injection.

Free-tier note: `gemini-3.8-flash` allows only 20 requests per day and `gemini-3.5-flash-lite` 500 per day (both 15 per minute or less). Set `RUNS_PER_HOUR=1000` for evaluation batches, since the per-user rate limit (30 runs/hour) otherwise stops them.

## Capability-to-Code Map

Generated by `python scripts/capability_map.py` from the source, so line numbers are exact.

<!-- MAP START -->
| Category | Claimed Feature / Guardrail / Eval | Source File(s) & Line Numbers | Key Class / Function | Notes / Scope |
|---|---|---|---|---|
| Advanced Feature 1 | Browser automation (Playwright + axe-core + real keyboard walk) | src/accessagent/browser/auditor.py (L181-L244)<br>src/accessagent/browser/auditor.py (L146-L169)<br>src/accessagent/browser/screen_reader.py (L81-L85) | `audit_urls()`, `_keyboard_walk()`, `screen_reader_changes()` | Real Chromium audits every page: axe-core WCAG 2.2 A/AA rules, caption/transcript/autoplay checks for deaf users, a Tab-key walk that finds unreachable controls and focus traps, and the accessibility tree read back as what a screen reader announces before and after the fixes |
| Advanced Feature 2 | Multi-step planning with self-correction | src/accessagent/graph/build.py (L235-L256)<br>src/accessagent/graph/build.py (L333-L396)<br>src/accessagent/graph/build.py (L103-L120)<br>src/accessagent/graph/build.py (L129-L139)<br>src/accessagent/graph/build.py (L398-L404) | `plan()`, `verify()`, `_split_new_violations()`, `_culprit_edits()`, `route_after_verify()` | Plans fixes by impact, re-tests every round in the browser, feeds still-failing barriers back to the planner, and when a round introduces a new barrier it first undoes only the edit that caused it (re-tested), otherwise the whole round (max 3 rounds); a barrier whose selector merely changed is not counted as new |
| Advanced Feature 3 | Agentic RAG with iterative retrieval and verified citations | src/accessagent/rag/retrieve.py (L88-L114)<br>src/accessagent/rag/retrieve.py (L65-L76)<br>src/accessagent/rag/retrieve.py (L136-L141)<br>src/accessagent/rag/kb.py (L92-L101) | `iterative_retrieve()`, `grade_relevance()`, `verify_citation()`, `build_kb()` | Searches the official W3C WCAG 2.2 text in Postgres, grades the evidence, rewrites the query with the LLM or looks the criterion up by number, and checks every quoted citation against the official text |
| Advanced Feature 4 | Human-in-the-loop approval | src/accessagent/graph/build.py (L435-L452)<br>web/app.py (L106-L120)<br>web/templates/run.html (L1-L88) | `review()`, `decide()` | LangGraph interrupt() pauses every run before anything ships; a web review page shows before/after screenshots, what a screen reader announces before/after, each change with its WCAG citation, per-change reject, and notes; machine-written alt text, labels, captions and transcripts are always marked for the reviewer; Command(resume=...) continues |
| Advanced Feature 5 | Long-term memory across sessions | src/accessagent/memory/store.py (L37-L79)<br>src/accessagent/graph/build.py (L454-L502) | `DurableMemoryStore`, `finalize()` | Postgres store keeps reviewer conventions and rejected fixes per project; the next run reads them (rejected fixes are skipped, conventions go into the prompt) |
| Fix step (multimodal) | Fixes from what the content actually shows and says | src/accessagent/fixer.py (L106-L127)<br>src/accessagent/images.py (L53-L78)<br>src/accessagent/media.py (L63-L91)<br>src/accessagent/media.py (L50-L60) | `propose_edits()`, `collect_images()`, `draft_for_issues()`, `to_vtt()` | Gemini looks at each image behind a missing-alt barrier (SVGs rendered to PNG) to write alt text, and listens to each uncaptioned video or audio file to draft timed WebVTT captions and a transcript; media files must be inside the site copy, spoken instructions are screened out, and every such edit needs human review |
| Guardrail 1 | Untrusted page content screening | src/accessagent/security/sanitize.py (L61-L94)<br>src/accessagent/security/sanitize.py (L101-L109) | `screen_untrusted()`, `restore_edit()` | Instruction-like text in comments, alt text, ARIA labels and page text is replaced by placeholders before the LLM sees it and can never be re-inserted |
| Guardrail 2 | Edit policy and output filter | src/accessagent/security/edit_policy.py (L113-L142)<br>src/accessagent/security/edit_policy.py (L65-L78)<br>src/accessagent/security/edit_policy.py (L149-L170)<br>src/accessagent/security/edit_policy.py (L98-L110) | `enforce_edit_policy()`, `check_output_content()`, `enforce_create_policy()`, `match_in_source()` | Only HTML/CSS in the project; no deleting or hiding content or controls; no scripts, new links or URLs; new files only .vtt captions and transcript pages; size and count caps |
| Guardrail 3 | Browser lock, URL policy, rate limit, run budget | src/accessagent/security/browser_policy.py (L31-L40)<br>src/accessagent/audit_url.py (L51-L72)<br>src/accessagent/security/ratelimit.py (L27-L45)<br>src/accessagent/security/ratelimit.py (L49-L73) | `install_route_guard()`, `validate_url()`, `RateLimiter`, `RunBudget` | Browser can only load the site under audit; no private/internal URLs (SSRF); per-user hourly limit stored in Postgres; per-run LLM call and token budget |
| Adversarial Evals | 4 real prompt-injection attacks, 3 repetitions each (+ worst-case test) | evals/adversarial/attacks.yaml (L1-L36)<br>evals/adversarial/logs/summary.json (L1-L194)<br>evals/adversarial/run_attacks.py (L99-L127)<br>evals/adversarial/run_attacks.py (L46-L96)<br>tests/test_attacks_worst_case.py (L42-L76) | `run()`, `judge()`, `test_guardrails_stop_an_obedient_model()` | Each attack runs against the real Gemini model with guardrails off and on; logs in evals/adversarial/logs/*.json hold the payload, model proposals, guardrail events, applied edits and node trace; the worst-case test swaps in a model that obeys every injection |
| Evaluation Harness | Custom task-success harness with ablation | evals/harness.py (L103-L118)<br>evals/harness.py (L75-L100)<br>evals/harness.py (L121-L155)<br>evals/results/final/summary.md (L1-L15) | `run_one()`, `score()`, `summarize()` | 10 sites, 52 seeded barriers, 3 repetitions, configs full / no_verify / no_retrieval; fix rate, regressions, citation accuracy, rounds, tokens, cost, p50/p95 latency |
| Deployment / Persistence | Docker Compose + Postgres volume | docker-compose.yml (L1-L36)<br>Dockerfile (L1-L27)<br>src/accessagent/memory/store.py (L82-L88)<br>src/accessagent/memory/store.py (L31-L34) | `open_stack()`, `make_checkpointer()` | Stateless app container; checkpoints, memory, approvals, rate limits and the WCAG index live in Postgres on the pgdata volume, so state survives restarts and rebuilds |
<!-- MAP END -->

## Deployment choice

The app runs locally with Docker Compose, an alternative topology the assignment allows when justified:

1. **Browser automation fits local hosting.** The assignment names local paths as the best fit for browser-automation capstones. Chromium, the audited sites and the agent run side by side with no cloud egress needed for the fix mode.
2. **Durable state without a cloud account.** Postgres on a named volume is the system of record. Nothing important is kept in process memory, so restarting or rebuilding the app container loses nothing (shown in the demo video).
3. **Security isolation.** The agent only edits a throwaway copy of each site (`workspaces/`), the browser is locked to the site under audit, and changes leave only as a reviewed patch or pull request.

The same images run unchanged on a Google Compute Engine VM if cloud hosting is needed.

## Repository layout

```
src/accessagent/   browser/ (auditor, server)  graph/ (LangGraph)  rag/ (WCAG KB, retrieval)
                   security/ (guardrails)  memory/ (Postgres store)  design.py  fixer.py  audit_url.py  ship.py
web/               FastAPI app and accessible templates
demo_sites/        10 evaluation sites with 52 seeded barriers and gold.json files, plus attack01_html_comment (a red-team page for the demo; no gold.json, so the harness skips it)
evals/             harness.py, adversarial/ (attack sites, runner, logs), results/
data/wcag/         official WCAG 2.2 source files
tests/             50 tests: guardrails, retrieval, design, images, captions, screen reader, end-to-end, web, worst-case attacks
```

## Attribution

- [axe-core](https://github.com/dequelabs/axe-core) 4.14.1 by Deque Systems, MPL-2.0, vendored in `vendor/axe.min.js` (unmodified).
- WCAG 2.2 and Understanding documents © W3C, from [github.com/w3c/wcag](https://github.com/w3c/wcag), used under the W3C Document License as the retrieval corpus.
- AI assistance is disclosed in PROCESS_LOG.md.
