"""Inclusive design suggestions, computed rather than guessed.

These go beyond the WCAG AA failures: they are optional improvements the
reviewer can accept one by one (each is shown with a before/after preview):
- colours that reach AAA contrast (7:1), computed from the page's own colours
- larger touch targets (44px, WCAG 2.5.5 AAA)
- a strong visible focus outline for keyboard users (2.4.13)
- readable caption styling for deaf and hard-of-hearing users
- reduced motion for people with vestibular disorders (2.3.3)
- comfortable text spacing (1.4.12)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)


def luminance(hex_color: str) -> float:
    def ch(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(fg: str, bg: str) -> float:
    a, b = sorted([luminance(fg), luminance(bg)], reverse=True)
    return (a + 0.05) / (b + 0.05)


def accessible_color(fg: str, bg: str, target: float) -> str:
    """Move fg toward black or white (whichever contrasts with bg) until it meets target."""
    toward = (0, 0, 0) if luminance(bg) > 0.18 else (255, 255, 255)
    r, g, b = _hex_to_rgb(fg)
    for i in range(0, 101):
        t = i / 100
        c = _rgb_to_hex((r + (toward[0] - r) * t, g + (toward[1] - g) * t, b + (toward[2] - b) * t))
        if contrast(c, bg) >= target:
            return c
    return _rgb_to_hex(toward)


def _selectors_using_color(css_text: str, color: str) -> list[str]:
    """Selectors whose rule sets `color:` to this colour (any hex spelling)."""
    want = _rgb_to_hex(_hex_to_rgb(color))
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", css_text):
        for m in re.finditer(r"(?<![-\w])color\s*:\s*(#[0-9a-fA-F]{3,6})", body):
            if _rgb_to_hex(_hex_to_rgb(m.group(1))) == want:
                out.append(sel.strip())
    return out


@dataclass
class Suggestion:
    id: str
    title: str
    who: str
    sc: str
    css: str
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


def suggest(violations: list[dict], css_text: str, has_media: bool, html_text: str) -> list[Suggestion]:
    out: list[Suggestion] = []
    # 1. AAA palette for every low-contrast colour pair found on the page
    pairs = {}
    for v in violations:
        d = v.get("data") or {}
        if v["rule"] == "color-contrast" and d.get("fgColor") and d.get("bgColor"):
            pairs[(d["fgColor"], d["bgColor"])] = d
    for fg, bg in pairs:
        aaa = accessible_color(fg, bg, 7.0)
        selectors = _selectors_using_color(css_text, fg)
        if not selectors:
            continue
        out.append(Suggestion(
            id=f"palette-{fg.strip('#')}", title=f"Use {aaa} instead of {fg} on {bg}",
            who="low-vision and older users", sc="1.4.6",
            css=f"{', '.join(selectors)} {{ color: {aaa}; }}",
            detail=f"Current ratio {contrast(fg, bg):.2f}:1. {aaa} gives {contrast(aaa, bg):.2f}:1, above the 7:1 AAA level."))
    # 2. focus outline if the stylesheet has none
    if ":focus" not in css_text:
        out.append(Suggestion("focus-outline", "Add a strong visible focus outline", "keyboard and screen-reader users",
                              "2.4.13", ":focus-visible { outline: 3px solid #1a56db; outline-offset: 2px; }",
                              "Keyboard users need to see where they are on the page."))
    # 3. larger touch targets
    if re.search(r"<(button|a|select|input)\b", html_text):
        out.append(Suggestion("touch-targets", "Make buttons and links at least 44px tall", "people with tremors or low vision",
                              "2.5.5", "button, select, input[type=submit], .btn, nav a { min-height: 44px; min-width: 44px; }",
                              "WCAG 2.5.5 (AAA) recommends 44 by 44 CSS pixels."))
    # 4. caption styling for media pages
    if has_media:
        out.append(Suggestion("caption-style", "Make captions easier to read", "deaf and hard-of-hearing users",
                              "1.2.2", "video::cue { font-size: 1.15em; background: rgba(0,0,0,.85); color: #fff; line-height: 1.4; }",
                              "High-contrast, larger captions are easier to follow."))
    # 5. reduced motion and 6. text spacing
    if "prefers-reduced-motion" not in css_text:
        out.append(Suggestion("reduced-motion", "Respect the reduced-motion setting", "people with vestibular disorders",
                              "2.3.3", "@media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; scroll-behavior: auto !important; } }",
                              "Turns off animation for users who ask their device for less motion."))
    if "line-height" not in css_text:
        out.append(Suggestion("text-spacing", "Comfortable line spacing", "people with dyslexia and low vision",
                              "1.4.12", "body { line-height: 1.5; } p { max-width: 70ch; }",
                              "Line height of 1.5 and shorter lines improve readability."))
    return out
