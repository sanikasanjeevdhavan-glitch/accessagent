"""What a screen reader would announce, before and after the fixes.

Chromium's accessibility tree is what screen readers read. Playwright exposes it as an ARIA
snapshot (role and accessible name of every element). We take it for each page of the original
site and of the fixed site, turn each line into the phrase a screen reader would say
("Add to order, button"), and keep only the lines that changed.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

from accessagent.browser.server import SiteServer
from accessagent.config import get_settings
from accessagent.security.browser_policy import install_route_guard

ROLE_WORDS = {"img": "image", "textbox": "edit text", "combobox": "combo box", "checkbox": "check box",
              "listitem": "list item", "heading": "heading", "link": "link", "button": "button"}
_LINE_RE = re.compile(r'^(?P<indent>\s*)- (?P<role>[a-z]+)(?: "(?P<name>(?:[^"\\]|\\.)*)")?(?P<attrs>(?: \[[^\]]*\])*)(?::\s*(?P<text>.*))?$')


def phrase(line: str) -> str | None:
    """Turn one ARIA snapshot line into a spoken phrase; None for structure-only lines."""
    m = _LINE_RE.match(line)
    if not m:
        return None
    role, name, text = m["role"], m["name"], (m["text"] or "").strip().strip('"')
    if role in {"generic", "group", "main", "banner", "navigation", "contentinfo", "list", "document", "region"} and not name:
        return None
    if role in {"text", "paragraph"}:
        return text or None
    spoken = ROLE_WORDS.get(role, role)
    attrs = " ".join(a.strip("[]") for a in re.findall(r"\[[^\]]*\]", m["attrs"] or ""))
    label = name or text
    out = f"{label}, {spoken}" if label else f"{spoken} (no name)"
    return f"{out} {attrs}".replace("level=", "level ").strip()


def announce_pages(site_dir: Path, pages: list[str] | None = None) -> dict[str, list[str]]:
    """{page: [spoken phrases in reading order]} for a local site folder."""
    site_dir = Path(site_dir)
    pages = pages or sorted(p.name for p in site_dir.glob("*.html"))
    s = get_settings()
    kwargs = {"args": ["--no-sandbox"]}
    if s.chromium_path:
        kwargs["executable_path"] = s.chromium_path
    out: dict[str, list[str]] = {}
    with SiteServer(site_dir) as base, sync_playwright() as pw:
        browser = pw.chromium.launch(**kwargs)
        try:
            for name in pages:
                page = browser.new_page()
                install_route_guard(page, {base}, [])
                page.goto(f"{base}/{name}", wait_until="load")
                snap = page.locator("body").aria_snapshot()
                out[name] = [p for p in (phrase(x) for x in snap.splitlines()) if p]
                page.close()
        finally:
            browser.close()
    return out


def compare(before: dict[str, list[str]], after: dict[str, list[str]], limit: int = 40) -> list[dict]:
    """[{"page", "before": [...], "after": [...]}] with only the phrases that changed, in order."""
    result = []
    for page in sorted(set(before) | set(after)):
        a, b = before.get(page, []), after.get(page, [])
        removed, added = [], []
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
            if op != "equal":
                removed += a[i1:i2]
                added += b[j1:j2]
        if removed or added:
            result.append({"page": page, "before": removed[:limit], "after": added[:limit]})
    return result


def screen_reader_changes(baseline: Path, workspace: Path) -> list[dict]:
    pages = sorted({p.name for p in Path(workspace).glob("*.html")} | {p.name for p in Path(baseline).glob("*.html")})
    before = announce_pages(baseline, [p for p in pages if (Path(baseline) / p).exists()])
    after = announce_pages(workspace, [p for p in pages if (Path(workspace) / p).exists()])
    return compare(before, after)
