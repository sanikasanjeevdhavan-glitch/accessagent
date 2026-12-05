from accessagent.design import accessible_color, contrast, suggest
from accessagent.rag.retrieve import iterative_retrieve, verify_citation


def test_accessible_color_meets_target():
    for fg, bg in [("#bbbbbb", "#ffffff"), ("#a0a0a0", "#ffffff"), ("#2a3440", "#101418")]:
        for target in (4.5, 7.0):
            assert contrast(accessible_color(fg, bg, target), bg) >= target


def test_design_suggestions_are_real_css():
    v = [{"rule": "color-contrast", "data": {"fgColor": "#bbbbbb", "bgColor": "#ffffff"}}]
    s = suggest(v, ".byline { color: #bbbbbb; }", True, "<button>x</button>")
    ids = {x.id for x in s}
    assert {"palette-bbbbbb", "focus-outline", "caption-style", "touch-targets"} <= ids
    pal = next(x for x in s if x.id == "palette-bbbbbb")
    assert pal.css.startswith(".byline {")


def test_iterative_retrieval_refetches_until_sufficient(conn):
    r = iterative_retrieve(conn, "image-alt", "Images must have alternative text", ["1.1.1"], None)
    assert r.evidence and r.evidence.sc == "1.1.1" and r.evidence.normative
    assert r.rounds[-1]["sufficient"]
    assert len(r.rounds) >= 1


def test_citation_verification(conn):
    assert verify_citation(conn, "1.2.2", "Captions are provided for all prerecorded audio content")
    assert not verify_citation(conn, "1.2.2", "Captions are optional for videos under ten minutes")
    assert not verify_citation(conn, "9.9.9", "anything at all here")
