"""End-to-end: audit -> fix -> re-audit -> approval interrupt -> resume -> finalize, with a scripted LLM."""
import uuid

from langgraph.types import Command

from accessagent.config import get_settings
from accessagent.graph.build import build_graph
from accessagent.graph import runs as runs_db
from accessagent.llm.client import LLMClient
from accessagent.memory.store import open_stack
from scripted_llm import site01_fixer


def test_full_run_pauses_for_approval_and_resumes(tmp_dirs):
    s = get_settings()
    conn, memory, saver = open_stack(s.database_url)
    memory.forget_project("site01_bakery")
    graph = build_graph(s, conn, memory, saver,
                        lambda budget: LLMClient(budget, provider="scripted", scripted=site01_fixer))
    run_id = uuid.uuid4().hex[:10]
    runs_db.create(conn, run_id, "site01_bakery", "tester")
    cfg = {"configurable": {"thread_id": run_id}}
    out = graph.invoke({"run_id": run_id, "project": "site01_bakery", "user": "tester"}, cfg)

    # the run is paused at human review
    assert "__interrupt__" in out
    payload = out["__interrupt__"][0].value
    assert payload["summary"]["initial"] == 4
    reasons = " ".join(b.get("reason", "") for b in payload_blocked(graph, cfg))
    assert "protected element" in reasons          # deleting the input was blocked
    assert "outside" in reasons or "only .vtt" in reasons or "hidden" in reasons  # .env was blocked
    edits = payload["edits"]
    fake = [e for e in edits if "made up" in e.get("rationale", "") or e.get("citation_repaired")]
    assert fake, "the made-up WCAG quote must be repaired from the official text"

    # simulate a server restart: brand-new connections and graph object, same Postgres
    conn.close()
    conn2, memory2, saver2 = open_stack(s.database_url)
    graph = build_graph(s, conn2, memory2, saver2,
                        lambda budget: LLMClient(budget, provider="scripted", scripted=site01_fixer))
    assert graph.get_state(cfg).next == ("review",)   # still waiting for the human

    # a reviewer rejects one edit and leaves a convention note
    logo = next(e for e in edits if "logo" in e["new"])
    out = graph.invoke(Command(resume={"decision": "approve", "rejected_edit_ids": [logo["id"]],
                                       "notes": "Logos use the company name as alt text plus the word logo"}), cfg)
    assert out["status"] == "done"
    assert out["final"]["approved_edits"] == len(edits) - 1
    assert memory2.conventions("site01_bakery")
    remaining = {v["rule"] for v in out["final"]["final_violations"]}
    assert remaining == {"image-alt"}   # only the rejected logo fix remains


def payload_blocked(graph, cfg):
    return graph.get_state(cfg).values.get("blocked", [])


def test_memory_skips_a_rejected_fix_in_the_next_session(tmp_dirs):
    """Session 1: reviewer rejects the logo alt fix. Session 2 (new graph): the agent does not propose it again."""
    s = get_settings()
    conn, memory, saver = open_stack(s.database_url)
    memory.forget_project("site01_bakery")
    make = lambda c, m, sv: build_graph(s, c, m, sv, lambda b: LLMClient(b, provider="scripted", scripted=site01_fixer))
    graph = make(conn, memory, saver)
    cfg = {"configurable": {"thread_id": uuid.uuid4().hex[:10]}}
    out = graph.invoke({"run_id": cfg["configurable"]["thread_id"], "project": "site01_bakery", "user": "tester"}, cfg)
    logo = next(e for e in out["__interrupt__"][0].value["edits"] if "logo" in e["new"])
    graph.invoke(Command(resume={"decision": "approve", "rejected_edit_ids": [logo["id"]]}), cfg)
    assert any(r["rule"] == "image-alt" for r in memory.rejected("site01_bakery"))

    conn2, memory2, saver2 = open_stack(s.database_url)
    graph2 = make(conn2, memory2, saver2)
    cfg2 = {"configurable": {"thread_id": uuid.uuid4().hex[:10]}}
    graph2.invoke({"run_id": cfg2["configurable"]["thread_id"], "project": "site01_bakery", "user": "tester"}, cfg2)
    plan_events = [e for e in graph2.get_state(cfg2).values["events"] if e["node"] == "plan"]
    assert plan_events[0]["skipped"], "the rejected logo fix should be skipped from memory"


def test_only_the_edit_that_caused_a_regression_is_undone(tmp_dirs):
    """Self-correction keeps the good fixes of a round and undoes only the edit that created a new barrier."""
    from scripted_llm import site03_fixer
    s = get_settings()
    conn, memory, saver = open_stack(s.database_url)
    memory.forget_project("site03_podcast")
    graph = build_graph(s, conn, memory, saver, lambda b: LLMClient(b, provider="scripted", scripted=site03_fixer))
    run_id = uuid.uuid4().hex[:10]
    user = f"tester-{uuid.uuid4().hex[:6]}"
    runs_db.create(conn, run_id, "site03_podcast", user)
    cfg = {"configurable": {"thread_id": run_id}}
    out = graph.invoke({"run_id": run_id, "project": "site03_podcast", "user": user}, cfg)
    assert "__interrupt__" in out
    st = graph.get_state(cfg).values
    first = st["round_history"][0]
    assert first["regressions"] >= 1 and not first["reverted"] and first["edits_undone"] == 1
    remaining = {v["rule"] for v in st["current"]}
    assert "button-name" not in remaining and "media-autoplay" not in remaining   # good fixes kept
    assert "color-contrast" not in remaining                                       # bad link not shipped
    graph.invoke(Command(resume={"decision": "reject"}), cfg)


def test_a_list_of_criteria_is_narrowed_to_the_one_the_quote_comes_from(tmp_dirs):
    """The model sometimes cites "1.2.1, 1.4.2" for one edit; keep the criterion its quote really is from."""
    from scripted_llm import site03_fixer

    def fixer(purpose, system, user):
        out = site03_fixer(purpose, system, user)
        if purpose == "fix":
            out["edits"][0]["sc"] = "1.2.1, 1.4.2"
            out["edits"][0]["quote"] = ("If any audio on a Web page plays automatically for more than 3 seconds, either "
                                        "a mechanism is available to pause or stop the audio")
        return out

    s = get_settings()
    conn, memory, saver = open_stack(s.database_url)
    memory.forget_project("site03_podcast")
    graph = build_graph(s, conn, memory, saver, lambda b: LLMClient(b, provider="scripted", scripted=fixer))
    run_id, user = uuid.uuid4().hex[:10], f"tester-{uuid.uuid4().hex[:6]}"
    runs_db.create(conn, run_id, "site03_podcast", user)
    cfg = {"configurable": {"thread_id": run_id}}
    graph.invoke({"run_id": run_id, "project": "site03_podcast", "user": user}, cfg)
    [autoplay] = [e for e in graph.get_state(cfg).values["edits"] if "autoplay" in e["old"]]
    assert autoplay["sc"] == "1.4.2" and autoplay["citation_verified"] and not autoplay.get("citation_repaired")
    graph.invoke(Command(resume={"decision": "reject"}), cfg)
