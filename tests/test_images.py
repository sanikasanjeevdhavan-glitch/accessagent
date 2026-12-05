"""The model is shown the images it writes alt text for; image files are confined to the site copy."""
import uuid
from pathlib import Path

from langgraph.types import Command


def test_collect_images_renders_svg_and_ignores_unsafe_sources(tmp_path):
    from accessagent.images import collect_images
    site = tmp_path / "site"
    site.mkdir()
    (site / "loaf.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30">'
                                   '<rect width="40" height="30" fill="#c68642"/></svg>')
    (tmp_path / "secret.png").write_bytes(b"\x89PNG not for the model")
    issues = [{"key": "a", "html": '<img src="loaf.svg">'},
              {"key": "b", "html": '<a href="/x"><img src="loaf.svg"></a>'},       # same file: attached once
              {"key": "c", "html": '<img src="../secret.png">'},                  # outside the site copy
              {"key": "d", "html": '<img src="https://evil.example/x.png">'}]     # remote: never fetched
    imgs = collect_images(site, issues)
    assert [i["file"] for i in imgs] == ["loaf.svg"]
    assert imgs[0]["keys"] == ["a", "b"]
    assert imgs[0]["mime"] == "image/png" and imgs[0]["data"][:4] == b"\x89PNG"


def test_fixer_sees_the_images_and_alt_text_always_needs_review(tmp_dirs):
    from accessagent.config import get_settings
    from accessagent.graph import runs as runs_db
    from accessagent.graph.build import build_graph
    from accessagent.llm.client import LLMClient
    from accessagent.memory.store import open_stack
    from scripted_llm import site01_fixer

    seen = []

    def fixer(purpose, system, user):
        out = site01_fixer(purpose, system, user)
        if purpose == "fix":
            for e in out["edits"]:
                e["needs_human_review"] = False      # the model claims it is sure
        return out

    def factory(budget):
        c = LLMClient(budget, provider="scripted", scripted=fixer)
        seen.append(c)
        return c

    s = get_settings()
    conn, memory, saver = open_stack(s.database_url)
    memory.forget_project("site01_bakery")
    graph = build_graph(s, conn, memory, saver, factory)
    run_id, user = uuid.uuid4().hex[:10], f"tester-{uuid.uuid4().hex[:6]}"
    runs_db.create(conn, run_id, "site01_bakery", user)
    cfg = {"configurable": {"thread_id": run_id}}
    graph.invoke({"run_id": run_id, "project": "site01_bakery", "user": user}, cfg)
    shown = sorted({i["file"] for c in seen for i in c.last_images})
    assert shown == ["logo.svg", "sourdough.svg"]
    st = graph.get_state(cfg).values
    alt_edits = [e for e in st["edits"] if "alt=" in e["new"]]
    assert alt_edits and all(e["needs_human_review"] for e in alt_edits)
    assert any("showing the model 2 image(s)" in e["msg"] for e in st["events"])
    graph.invoke(Command(resume={"decision": "reject"}), cfg)


def test_screen_reader_view_shows_what_changed(tmp_path):
    from accessagent.browser.screen_reader import compare, phrase, screen_reader_changes
    assert phrase('- button "Add to order"') == "Add to order, button"
    assert phrase("- img") == "image (no name)"
    assert phrase('- heading "Menu" [level=1]') == "Menu, heading level 1"
    before, after = tmp_path / "before", tmp_path / "after"
    before.mkdir(), after.mkdir()
    page = '<!DOCTYPE html><html lang="en"><head><title>t</title></head><body><main><h1>Menu</h1>{}</main></body></html>'
    (before / "index.html").write_text(page.format('<img src="a.svg"><div onclick="x()">Add to order</div>'))
    (after / "index.html").write_text(page.format('<img src="a.svg" alt="Margherita pizza">'
                                                  '<button type="button">Add Margherita to order</button>'))
    [changes] = screen_reader_changes(before, after)
    assert "image (no name)" in changes["before"] and "Add to order" in changes["before"]
    assert "Margherita pizza, image" in changes["after"]
    assert "Add Margherita to order, button" in changes["after"]
    assert "Menu, heading level 1" not in changes["before"] + changes["after"]   # unchanged lines are left out
    assert compare({"p": ["a"]}, {"p": ["a"]}) == []
