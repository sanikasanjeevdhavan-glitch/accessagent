import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))


def test_harness_scores_a_run(tmp_dirs):
    import harness
    from accessagent.config import get_settings
    from accessagent.graph.build import build_graph
    from accessagent.llm.client import LLMClient
    from accessagent.memory.store import open_stack
    from scripted_llm import site01_fixer

    s = get_settings()
    conn, memory, saver = open_stack(s.database_url)
    graph = build_graph(s, conn, memory, saver, lambda b: LLMClient(b, provider="scripted", scripted=site01_fixer))
    rec = harness.run_one(graph, conn, memory, s.sites_dir / "site01_bakery", "full", 1, user=f"evaluator-{uuid.uuid4().hex[:6]}")
    assert rec["status"] == "done" and rec["seeded"] == 4
    assert rec["resolved"] == 4 and rec["fix_rate"] == 1.0 and rec["regressions"] == 0
    summary = harness.summarize([rec, rec | {"rep": 2}])
    assert summary["full"]["fix_rate_pooled"]["mean"] == 1.0
    harness.write_markdown(summary, tmp_dirs / "s.md", {"date": "d", "model": "m", "sites": 1, "runs": 2})
    assert "| full |" in (tmp_dirs / "s.md").read_text()
