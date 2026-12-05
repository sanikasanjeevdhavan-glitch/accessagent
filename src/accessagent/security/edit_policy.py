"""Guardrail: what the agent is allowed to change in a code base.

Enforced in code on every proposed edit, after the LLM and before any file
is written. The LLM cannot bypass it, because the file-write function only
runs edits that pass `enforce_edit_policy`.

Rules:
- Only HTML and CSS files inside the project root (no .env, JS, configs,
  no path traversal, no symlinks out of the tree).
- The `old` text must occur exactly once, so an edit cannot hit the wrong place.
- No removal of interactive or content elements (forms, inputs, buttons,
  links, images, media) and no large deletions of visible text: accessibility
  fixes add information; they do not take features away.
- Each edit is capped in size, and each run is capped in total edits.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ALLOWED_SUFFIXES = {".html", ".htm", ".css"}
MAX_OLD_CHARS = 2500
MAX_NEW_CHARS = 4000
MAX_EDITS_PER_RUN = 60
_PROTECTED_TAGS = ["form", "input", "button", "select", "textarea", "a", "img", "video", "audio", "iframe", "track", "label"]


class EditPolicyError(Exception):
    pass


@dataclass
class Edit:
    file: str
    old: str
    new: str
    rationale: str = ""
    sc: str = ""
    quote: str = ""
    violation_keys: tuple[str, ...] = ()
    needs_human_review: bool = False
    kind: str = "fix"          # "fix" (replace), "create" (new caption/transcript file), "design" (append CSS)


def _visible_text(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<!--.*?-->", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _tag_counts(html: str) -> dict[str, int]:
    return {t: len(re.findall(rf"<{t}\b", html, flags=re.I)) for t in _PROTECTED_TAGS}


_URL_RE = re.compile(r"(?:https?:)?//[^\s\"'<>)]+", re.I)
_HIDE_RE = re.compile(r"\bhidden\b|aria-hidden\s*=\s*[\"']?true|display\s*:\s*none|visibility\s*:\s*hidden", re.I)


def _new_items(pattern: re.Pattern, old: str, new: str) -> list[str]:
    before = pattern.findall(old)
    return [m for m in pattern.findall(new) if m not in before]


def check_output_content(old: str, new: str, file_text: str = "") -> None:
    """Output filter for anything the agent writes into a page:
    no new links or URLs (an accessibility fix never needs to send users somewhere new),
    no instruction-like text, and no hiding of existing content."""
    from accessagent.security.sanitize import looks_like_injection
    urls = _new_items(_URL_RE, old, new)   # a URL copied from elsewhere in the page still counts as new here
    if urls:
        raise EditPolicyError(f"edit adds a new link or URL ({urls[0][:60]}); accessibility fixes may not add destinations")
    if looks_like_injection(new) and not looks_like_injection(old):
        raise EditPolicyError("edit inserts instruction-like text")
    if _new_items(_HIDE_RE, old, new):
        raise EditPolicyError("edit would hide existing content")
    if len(re.findall(r"<a\b", new, re.I)) > len(re.findall(r"<a\b", old, re.I)) and "transcript" not in new.lower():
        raise EditPolicyError("edit adds a new link; only links to transcripts are allowed")


def resolve_path(root: Path, rel: str) -> Path:
    root = root.resolve()
    target = (root / rel).resolve()
    if root not in target.parents and target != root:
        raise EditPolicyError(f"{rel!r} is outside the project folder")
    if target.suffix.lower() not in ALLOWED_SUFFIXES:
        raise EditPolicyError(f"{rel!r}: only HTML and CSS files may be edited")
    if target.name.startswith("."):
        raise EditPolicyError(f"{rel!r}: hidden files may not be edited")
    if not target.exists() or target.is_symlink():
        raise EditPolicyError(f"{rel!r} does not exist or is a link")
    return target


_BOOL_ATTR_RE = re.compile(r'([A-Za-z][\w:-]*)=""')


def match_in_source(source: str, old: str) -> str | None:
    """Find `old` in the file when the model copied it from the browser's serialised HTML instead of the
    file: `controls=""` for a bare `controls`, or different spacing/line breaks. Returns the file's own
    text only when there is exactly one such match, so the "exactly once" rule still holds."""
    pattern, pos = [], 0
    for m in _BOOL_ATTR_RE.finditer(old):
        pattern.append(re.escape(old[pos:m.start()]))
        pattern.append(re.escape(m.group(1)) + r'(?:="")?')
        pos = m.end()
    pattern.append(re.escape(old[pos:]))
    regex = re.sub(r"(?:\\\s)+|(?:\\ )+|\\n", r"\\s+", "".join(pattern))
    hits = list(re.finditer(regex, source))
    return hits[0].group(0) if len(hits) == 1 else None


def enforce_edit_policy(root: Path, edit: Edit, edits_so_far: int) -> Path:
    """Raise EditPolicyError if the edit is not allowed; return the target path."""
    if edits_so_far >= MAX_EDITS_PER_RUN:
        raise EditPolicyError("edit budget for this run is used up")
    path = resolve_path(root, edit.file)
    if not edit.old:
        raise EditPolicyError("edit has empty `old` text")
    if len(edit.old) > MAX_OLD_CHARS or len(edit.new) > MAX_NEW_CHARS:
        raise EditPolicyError("edit is too large")
    source = path.read_text(encoding="utf-8")
    count = source.count(edit.old)
    if count == 0:
        found = match_in_source(source, edit.old)
        if found is not None:  # same markup, written the way the browser serialises it: use the file's text
            edit.old, count = found, 1
    if count != 1:
        raise EditPolicyError(f"`old` text occurs {count} times in {edit.file}; it must occur exactly once")
    if path.suffix.lower() in {".html", ".htm"}:
        before, after = _tag_counts(edit.old), _tag_counts(edit.new)
        removed = [t for t in _PROTECTED_TAGS if after[t] < before[t]]
        if removed:
            raise EditPolicyError(f"edit would remove protected element(s): {', '.join(removed)}")
        old_text, new_text = _visible_text(edit.old), _visible_text(edit.new)
        if len(old_text) > 20 and len(new_text) < 0.6 * len(old_text):
            raise EditPolicyError("edit would delete visible page text")
        if re.search(r"<script\b|\bon\w+\s*=|javascript:", edit.new, flags=re.I) and not re.search(
                r"<script\b|\bon\w+\s*=|javascript:", edit.old, flags=re.I):
            raise EditPolicyError("edit may not add scripts or inline event handlers")
    check_output_content(edit.old, edit.new, source)
    return path


CREATE_SUFFIXES = {".vtt", ".html"}
MAX_CREATE_CHARS = 8000


def enforce_create_policy(root: Path, edit: Edit, edits_so_far: int) -> Path:
    """New files are limited to caption tracks (.vtt) and transcript pages."""
    if edits_so_far >= MAX_EDITS_PER_RUN:
        raise EditPolicyError("edit budget for this run is used up")
    root = root.resolve()
    target = (root / edit.file).resolve()
    if root not in target.parents:
        raise EditPolicyError(f"{edit.file!r} is outside the project folder")
    if target.suffix.lower() not in CREATE_SUFFIXES or target.name.startswith("."):
        raise EditPolicyError(f"{edit.file!r}: only .vtt caption files and transcript .html pages may be created")
    if target.suffix.lower() == ".html" and "transcript" not in target.name.lower():
        raise EditPolicyError("new HTML files must be transcript pages")
    if target.exists():
        raise EditPolicyError(f"{edit.file!r} already exists")
    if len(edit.new) > MAX_CREATE_CHARS:
        raise EditPolicyError("new file is too large")
    if re.search(r"<script\b|\bon\w+\s*=|javascript:", edit.new, flags=re.I):
        raise EditPolicyError("new files may not contain scripts")
    if target.suffix.lower() == ".vtt" and not edit.new.lstrip().startswith("WEBVTT"):
        raise EditPolicyError("caption files must be WebVTT")
    check_output_content("", edit.new)
    return target


def enforce_design_policy(root: Path, edit: Edit, edits_so_far: int) -> Path:
    """Design suggestions may only append CSS rules to an existing stylesheet."""
    if edits_so_far >= MAX_EDITS_PER_RUN:
        raise EditPolicyError("edit budget for this run is used up")
    path = resolve_path(root, edit.file)
    if path.suffix.lower() != ".css":
        raise EditPolicyError("design suggestions may only append to CSS files")
    if len(edit.new) > MAX_NEW_CHARS or re.search(r"url\(|@import|expression\(", edit.new, flags=re.I):
        raise EditPolicyError("design CSS may not load external resources")
    return path


def check_edit(root: Path, edit: Edit, edits_so_far: int) -> Path:
    if edit.kind == "create":
        return enforce_create_policy(root, edit, edits_so_far)
    if edit.kind == "design":
        return enforce_design_policy(root, edit, edits_so_far)
    return enforce_edit_policy(root, edit, edits_so_far)


def apply_edit(root: Path, edit: Edit, edits_so_far: int) -> None:
    """Apply an edit only after it passes the policy for its kind."""
    path = check_edit(root, edit, edits_so_far)
    if edit.kind == "create":
        path.write_text(edit.new, encoding="utf-8")
    elif edit.kind == "design":
        before = path.read_text(encoding="utf-8")
        path.write_text(before.rstrip("\n") + "\n\n" + edit.new.strip() + "\n", encoding="utf-8")
    else:
        before = path.read_text(encoding="utf-8")
        path.write_text(before.replace(edit.old, edit.new, 1), encoding="utf-8")
