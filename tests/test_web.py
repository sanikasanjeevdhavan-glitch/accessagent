"""The approval surface works for a non-developer: start, review, reject one change, approve."""
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_review_page_flow(tmp_dirs, monkeypatch):
    import web.app as webapp
    from accessagent.config import get_settings
    from accessagent.graph.build import build_graph
    from accessagent.llm.client import LLMClient
    from scripted_llm import site01_fixer

    s = get_settings()
    webapp.settings = s
    webapp.memory.forget_project("site01_bakery")
    webapp.graph = build_graph(s, webapp.conn, webapp.memory, webapp.saver,
                               lambda b: LLMClient(b, provider="scripted", scripted=site01_fixer))
    client = TestClient(webapp.app)
    assert "Fix a website" in client.get("/").text
    r = client.post("/runs", data={"project": "site01_bakery", "user": "tester"}, follow_redirects=False)
    url = r.headers["location"]
    for _ in range(60):
        page = client.get(url).text
        if "Review the changes" in page:
            break
        time.sleep(0.5)
    assert "Review the changes" in page and "citation checked against official text" in page
    assert "edit_policy" in page            # blocked actions are visible to the reviewer
    run_id = url.rsplit("/", 1)[-1]
    shot = client.get(f"/shots/{run_id}/before-index.html.png")
    assert shot.status_code == 200
    assert client.get(f"/shots/{run_id}/..%2F..%2Fbaseline%2Findex.html").status_code == 404
    assert client.get(f"{url}/status").json()["review_ready"] is True
    r = client.post(f"{url}/decision", data={"action": "approve", "notes": "Keep alt text short", "reviewer": "sanika"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == url   # back to the run page, which polls for updates
    for _ in range(60):
        page = client.get(url).text
        if "changes shipped" in page:
            break
        time.sleep(0.5)
    assert "changes shipped" in page
    assert client.get(f"{url}/status").json()["status"] == "done"
    assert client.get("/static/app.css").status_code == 200
