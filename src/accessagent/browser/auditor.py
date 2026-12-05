"""Audit a site in a real Chromium browser.

Three kinds of checks run on every page:
1. axe-core (WCAG 2.0/2.1/2.2 A and AA rules) for the standard checks.
2. Media checks for deaf and hard-of-hearing users: captions on video,
   transcripts for audio, and no sound that plays on its own.
3. A real keyboard walk: the browser presses Tab through the page and
   records which elements receive focus, which finds clickable elements a
   keyboard or screen-reader user can never reach, and focus traps.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path

from playwright.sync_api import sync_playwright

from accessagent.config import ROOT, get_settings
from accessagent.security.browser_policy import check_url, install_route_guard

AXE_JS = (ROOT / "vendor" / "axe.min.js").read_text(encoding="utf-8")
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

# Rules whose job is done better by our own media checks below; drop the axe
# duplicate so each barrier is counted once.
DUPLICATE_AXE_RULES = {"video-caption", "audio-caption", "no-autoplay-audio"}

CUSTOM_RULES = {
    "media-captions": ("1.2.2", "serious", "Video has no captions track for deaf and hard-of-hearing users"),
    "audio-transcript": ("1.2.1", "serious", "Audio has no transcript for deaf and hard-of-hearing users"),
    "media-autoplay": ("1.4.2", "serious", "Media plays sound automatically, which drowns out screen readers"),
    "kbd-unreachable": ("2.1.1", "critical", "Clickable element cannot be reached with the keyboard"),
    "kbd-trap": ("2.1.2", "critical", "Keyboard focus gets trapped"),
}

_CSS_PATH_JS = """
window.__cssPath = function(el) {
  if (el.id) return '#' + CSS.escape(el.id);
  const parts = [];
  while (el && el.nodeType === 1 && el !== document.documentElement) {
    let part = el.localName;
    const parent = el.parentElement;
    if (parent) {
      const same = Array.from(parent.children).filter(c => c.localName === el.localName);
      if (same.length > 1) part += ':nth-child(' + (Array.from(parent.children).indexOf(el) + 1) + ')';
    }
    parts.unshift(part);
    el = parent;
  }
  return parts.join(' > ');
};
"""

_MEDIA_CHECK_JS = """
async () => {
  const out = [];
  const snip = el => el.outerHTML.slice(0, 250);
  for (const v of document.querySelectorAll('video')) {
    const t = v.querySelector('track[kind="captions"], track[kind="subtitles"]');
    let ok = false;
    if (t && t.getAttribute('src')) {
      try { const r = await fetch(t.src); ok = r.ok && (await r.text()).trim().startsWith('WEBVTT'); } catch (e) { ok = false; }
    }
    if (!ok) out.push({rule: 'media-captions', target: __cssPath(v), html: snip(v)});
  }
  for (const a of document.querySelectorAll('audio')) {
    const scope = a.parentElement || document.body;
    const described = a.getAttribute('aria-describedby');
    const hasLink = Array.from(scope.querySelectorAll('a, details, section'))
      .some(e => /transcript/i.test(e.textContent || ''));
    // a transcript link must point at a page that exists
    let linkOk = false;
    for (const a of scope.querySelectorAll('a[href]')) {
      if (/transcript/i.test(a.textContent || '')) {
        try { const r = await fetch(a.href); linkOk = linkOk || r.ok; } catch (e) {}
      }
    }
    if (!(described || (hasLink && linkOk))) out.push({rule: 'audio-transcript', target: __cssPath(a), html: snip(a)});
  }
  document.querySelectorAll('video[autoplay], audio[autoplay]').forEach(m => {
    if (!m.muted && !m.hasAttribute('muted')) out.push({rule: 'media-autoplay', target: __cssPath(m), html: snip(m)});
  });
  return out;
}
"""

_CLICKABLES_JS = """
() => Array.from(document.querySelectorAll('[onclick], [role="button"], [role="link"], [role="checkbox"]'))
  .map(el => ({target: __cssPath(el), html: el.outerHTML.slice(0, 250)}))
"""


@dataclass
class Violation:
    rule: str
    source: str            # "axe" or "custom"
    impact: str
    target: str
    html: str
    help: str
    sc: list[str]          # WCAG success criteria, e.g. ["1.1.1"]
    page: str
    data: dict = field(default_factory=dict)   # e.g. colours and ratio for contrast

    @property
    def key(self) -> str:
        return f"{self.page}|{self.rule}|{self.target}"


@dataclass
class AuditResult:
    violations: list[Violation] = field(default_factory=list)
    screenshots: dict[str, str] = field(default_factory=dict)
    focus_order: dict[str, list[str]] = field(default_factory=dict)
    blocked_requests: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "violations": [asdict(v) | {"key": v.key} for v in self.violations],
            "screenshots": self.screenshots,
            "focus_order": self.focus_order,
            "blocked_requests": self.blocked_requests,
        }


def _sc_from_tags(tags: list[str]) -> list[str]:
    """axe tags like 'wcag111' or 'wcag1412' -> '1.1.1' / '1.4.12'."""
    out = []
    for t in tags:
        if t.startswith("wcag") and t[4:].isdigit() and len(t) >= 7:
            d = t[4:]
            out.append(f"{d[0]}.{d[1]}.{d[2:]}")
    return out


def _node_data(node: dict) -> dict:
    for part in node.get("any", []) + node.get("all", []) + node.get("none", []):
        d = part.get("data")
        if isinstance(d, dict) and "fgColor" in d:
            return {k: d.get(k) for k in ("fgColor", "bgColor", "contrastRatio", "expectedContrastRatio", "fontSize", "fontWeight")}
    return {}


def _keyboard_walk(page, max_tabs: int = 80) -> tuple[list[str], bool]:
    """Press Tab repeatedly; return the focus order and whether focus got stuck."""
    order: list[str] = []
    stuck = False
    page.evaluate("document.activeElement && document.activeElement.blur()")
    repeat = 0
    for _ in range(max_tabs):
        page.keyboard.press("Tab")
        tgt = page.evaluate("document.activeElement && document.activeElement !== document.body ? __cssPath(document.activeElement) : null")
        if tgt is None:
            break
        if order and tgt == order[-1]:
            repeat += 1
            # date/time inputs take a few Tab stops, and a <video>/<audio> with controls takes one per built-in
            # button (play, seek, volume, captions, full screen...); a real trap repeats far more
            media = page.evaluate("['VIDEO', 'AUDIO'].includes(document.activeElement.tagName)")
            if repeat >= (20 if media else 8):
                stuck = True
                break
            continue
        if tgt in order:  # wrapped around to the start
            break
        order.append(tgt)
    return order, stuck


def audit_site(site_dir: Path, base_url: str, pages: list[str] | None = None,
               shots_dir: Path | None = None, tag: str = "audit") -> AuditResult:
    """Audit a local site served at base_url (see browser/server.py)."""
    site_dir = Path(site_dir)
    pages = pages or sorted(p.name for p in site_dir.glob("*.html"))
    origin = base_url.rstrip("/")
    return audit_urls({p: f"{origin}/{p}" for p in pages}, {origin}, shots_dir, tag)


def audit_urls(pages: dict[str, str], allowed_origins: set[str], shots_dir: Path | None = None,
               tag: str = "audit", subresource_origins: set[str] | None = None) -> AuditResult:
    """Audit pages {name: url}. The browser may only load allowlisted origins."""
    settings = get_settings()
    result = AuditResult()
    load_ok = set(allowed_origins) | set(subresource_origins or ())

    with sync_playwright() as pw:
        launch_kwargs = {"args": ["--no-sandbox", "--autoplay-policy=no-user-gesture-required"]}
        if settings.chromium_path:
            launch_kwargs["executable_path"] = settings.chromium_path
        browser = pw.chromium.launch(**launch_kwargs)
        try:
            for page_name, url in pages.items():
                check_url(url, set(allowed_origins))
                page = browser.new_page(viewport={"width": 1100, "height": 800})
                install_route_guard(page, load_ok, result.blocked_requests)
                page.add_init_script(_CSS_PATH_JS)
                page.goto(url, wait_until="load", timeout=45000)
                page.wait_for_timeout(300)

                page.add_script_tag(content=AXE_JS)
                axe = page.evaluate(
                    "async (tags) => await axe.run(document, {runOnly: {type: 'tag', values: tags}, resultTypes: ['violations']})",
                    WCAG_TAGS,
                )
                for v in axe["violations"]:
                    if v["id"] in DUPLICATE_AXE_RULES:
                        continue
                    for node in v["nodes"]:
                        result.violations.append(Violation(
                            rule=v["id"], source="axe", impact=v.get("impact") or "moderate",
                            target=" ".join(node["target"]) if isinstance(node["target"][0], str) else json.dumps(node["target"]),
                            html=node["html"][:250], help=v["help"], sc=_sc_from_tags(v["tags"]) or ["4.1.2"],
                            page=page_name, data=_node_data(node)))

                for m in page.evaluate(_MEDIA_CHECK_JS):
                    sc, impact, helptext = CUSTOM_RULES[m["rule"]]
                    result.violations.append(Violation(m["rule"], "custom", impact, m["target"], m["html"],
                                                       helptext, [sc], page_name))

                clickables = page.evaluate(_CLICKABLES_JS)
                order, stuck = _keyboard_walk(page)
                result.focus_order[page_name] = order
                reached = set(order)
                for c in clickables:
                    if c["target"] not in reached:
                        sc, impact, helptext = CUSTOM_RULES["kbd-unreachable"]
                        result.violations.append(Violation("kbd-unreachable", "custom", impact, c["target"],
                                                           c["html"], helptext, [sc], page_name))
                if stuck:
                    sc, impact, helptext = CUSTOM_RULES["kbd-trap"]
                    result.violations.append(Violation("kbd-trap", "custom", impact, order[-1] if order else "body",
                                                       "", helptext, [sc], page_name))

                if shots_dir:
                    shots_dir.mkdir(parents=True, exist_ok=True)
                    shot = shots_dir / (f"{tag}-" + re.sub(r"[^A-Za-z0-9_.-]+", "_", page_name) + ".png")
                    page.screenshot(path=str(shot), full_page=True)
                    result.screenshots[page_name] = str(shot)
                page.close()
        finally:
            browser.close()
    return result
