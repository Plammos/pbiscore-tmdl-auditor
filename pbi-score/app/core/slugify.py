"""URL slug generation for forum posts."""
from __future__ import annotations

import re
import secrets


def generate_slug(title: str) -> str:
    """Generate a URL-safe slug from a title with a 6-char random suffix.

    Example: "How to create YTD measure?" -> "how-to-create-ytd-measure-a1b2c3"
    """
    slug = title.lower().strip()
    slug = re.sub(r"[^\w\s-]", "", slug)  # remove non-word chars except spaces/hyphens
    slug = re.sub(r"[\s_]+", "-", slug)  # collapse whitespace/underscores to hyphens
    slug = re.sub(r"-+", "-", slug)  # collapse multiple hyphens
    slug = slug.strip("-")
    # Truncate to keep URLs reasonable (max ~80 chars before suffix)
    slug = slug[:80].rstrip("-")
    suffix = secrets.token_hex(3)  # 6 hex chars
    return f"{slug}-{suffix}" if slug else suffix
