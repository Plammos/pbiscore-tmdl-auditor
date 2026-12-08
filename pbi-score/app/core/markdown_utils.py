"""Markdown rendering with HTML sanitization for forum posts."""
from __future__ import annotations

import bleach
import markdown

_ALLOWED_TAGS = [
    "a", "abbr", "b", "blockquote", "br", "code", "dd", "del", "dl", "dt",
    "em", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img", "li",
    "ol", "p", "pre", "strong", "sub", "sup", "table", "tbody", "td",
    "th", "thead", "tr", "ul",
]

_ALLOWED_ATTRS = {
    "a": ["href", "title", "rel"],
    "img": ["src", "alt", "title", "width", "height"],
    "abbr": ["title"],
    "td": ["align"],
    "th": ["align"],
    "code": ["class"],  # for syntax highlighting class names
}

_ALLOWED_PROTOCOLS = ["http", "https", "mailto"]

_md = markdown.Markdown(
    extensions=["fenced_code", "tables", "nl2br", "sane_lists"],
    output_format="html",
)


def render_markdown(raw: str) -> str:
    """Convert Markdown to safe HTML. Strips XSS vectors via bleach."""
    _md.reset()
    html = _md.convert(raw)
    safe = bleach.clean(
        html,
        tags=_ALLOWED_TAGS,
        attributes=_ALLOWED_ATTRS,
        protocols=_ALLOWED_PROTOCOLS,
        strip=True,
    )
    # Ensure external links open in new tab with noopener
    safe = safe.replace("<a ", '<a target="_blank" rel="noopener noreferrer" ')
    return safe
