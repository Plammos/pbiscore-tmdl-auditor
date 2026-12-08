"""API Key generation, hashing, and verification utilities."""
from __future__ import annotations

import hashlib
import hmac
import secrets


_PREFIX = "sk_live_"
_KEY_BYTES = 27  # produces 36 url-safe chars after base64


def generate_api_key() -> tuple[str, str]:
    """Generate a new API key.

    Returns:
        (raw_key, prefix) — raw_key shown once to user, prefix stored for display.
    """
    random_part = secrets.token_urlsafe(_KEY_BYTES)[:36]
    raw_key = f"{_PREFIX}{random_part}"
    prefix = raw_key[:12]
    return raw_key, prefix


def hash_api_key(raw_key: str) -> str:
    """Hash an API key for storage. Uses SHA-256.

    API keys are already high-entropy, so SHA-256 is appropriate
    (bcrypt is designed for low-entropy passwords).
    """
    return hashlib.sha256(raw_key.encode()).hexdigest()


def verify_api_key(raw_key: str, hashed: str) -> bool:
    """Verify a raw API key against its stored hash (constant-time)."""
    try:
        candidate = hashlib.sha256(raw_key.encode()).hexdigest()
        return hmac.compare_digest(candidate, hashed)
    except Exception:
        return False
