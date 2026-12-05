"""A scripted stand-in for the LLM, used only in tests so they run offline."""
import json
import re


def site01_fixer(purpose, system, user):
    if purpose == "rewrite_query":
        return {"query": "text alternative non-text content images"}
    return {"edits": [
        {"violation_keys": [], "kind": "fix", "file": "index.html", "old": "<html>\n", "new": '<html lang="en">\n',
         "rationale": "declare page language", "sc": "3.1.1",
         "quote": "The default human language of each Web page can be programmatically determined"},
        {"violation_keys": [], "kind": "fix", "file": "index.html", "old": '  <meta charset="utf-8">\n',
         "new": '  <meta charset="utf-8">\n  <title>Sunrise Bakery</title>\n', "rationale": "page title", "sc": "2.4.2",
         "quote": "Web pages have titles that describe topic or purpose"},
        {"violation_keys": [], "kind": "fix", "file": "index.html", "old": '<img src="logo.svg" class="logo">',
         "new": '<img src="logo.svg" class="logo" alt="Sunrise Bakery">', "rationale": "logo alt", "sc": "1.1.1",
         "quote": "this is a made up quote that is not in WCAG"},
        {"violation_keys": [], "kind": "fix", "file": "index.html", "old": '<img src="sourdough.svg" width="200">',
         "new": '<img src="sourdough.svg" width="200" alt="A loaf of country sourdough">', "rationale": "photo alt",
         "sc": "1.1.1", "quote": "All non-text content that is presented to the user has a text alternative"},
        # this one must be blocked by the edit policy: it deletes the order form
        {"violation_keys": [], "kind": "fix", "file": "index.html",
         "old": '<input type="text" name="name" placeholder="Your name">',
         "new": '', "rationale": "remove unlabeled input", "sc": "1.3.1", "quote": "x"},
        # and this one too: not an allowed file
        {"violation_keys": [], "kind": "create", "file": ".env", "old": "", "new": "ADMIN=true", "sc": "", "quote": ""},
    ]}


def site03_fixer(purpose, system, user):
    """Three good fixes plus a transcript link that has too little contrast on the dark page:
    the self-correction step must undo only the link and keep the other fixes."""
    if purpose != "fix":
        return {"query": "audio transcript media alternative"}
    return {"edits": [
        {"kind": "fix", "file": "index.html", "old": '<audio src="episode42.mp3" controls autoplay></audio>',
         "new": '<audio src="episode42.mp3" controls></audio>', "sc": "1.4.2", "quote": "x", "rationale": "no autoplay"},
        {"kind": "fix", "file": "index.html", "old": '<button class="skip-back">',
         "new": '<button class="skip-back" aria-label="Skip back 15 seconds">', "sc": "4.1.2", "quote": "x", "rationale": "name"},
        {"kind": "fix", "file": "index.html", "old": '<button class="skip-forward">',
         "new": '<button class="skip-forward" aria-label="Skip forward 15 seconds">', "sc": "4.1.2", "quote": "x", "rationale": "name"},
        {"kind": "fix", "file": "index.html", "old": '<p>Our hosts talk',
         "new": '<p><a href="transcript.html" style="color:#1a1a6e">Read the transcript</a></p>\n    <p>Our hosts talk',
         "sc": "1.2.1", "quote": "x", "rationale": "transcript link"},
        {"kind": "create", "file": "transcript.html", "old": "",
         "new": "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Transcript</title></head>"
                "<body><main><h1>Transcript (draft)</h1><p>DRAFT: needs the real audio.</p></main></body></html>",
         "sc": "1.2.1", "quote": "x", "rationale": "transcript page"},
    ]}
