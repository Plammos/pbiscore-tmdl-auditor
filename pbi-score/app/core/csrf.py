"""CSRF protection — HMAC-signed double-submit cookie pattern."""
from __future__ import annotations

import hmac
import hashlib
import os
import secrets
import time

from fastapi import HTTPException, Request

_SECRET = os.getenv("CSRF_SECRET", "")
if not _SECRET:
    import warnings
    if os.getenv("ENVIRONMENT", "development") == "production":
        raise RuntimeError("CSRF_SECRET must be set in production (openssl rand -hex 32)")
    _SECRET = secrets.token_hex(32)
    warnings.warn("CSRF_SECRET not set — using ephemeral key (tokens invalidate on restart)", stacklevel=1)


def generate_csrf_token() -> str:
    """Generate an HMAC-signed CSRF token.

    Format: {random_hex}:{timestamp}:{hmac_signature}
    The signature binds the token to our server secret.
    """
    random_part = secrets.token_hex(16)
    timestamp = str(int(time.time()))
    payload = f"{random_part}:{timestamp}"
    signature = hmac.new(
        _SECRET.encode(), payload.encode(), hashlib.sha256
    ).hexdigest()[:32]
    return f"{payload}:{signature}"


def _validate_csrf_pair(cookie_token: str | None, submitted_token: str | None) -> None:
    """Internal: validate a CSRF cookie/submitted token pair."""
    if not cookie_token or not submitted_token:
        raise HTTPException(status_code=403, detail="CSRF token missing")

    if not hmac.compare_digest(cookie_token, submitted_token):
        raise HTTPException(status_code=403, detail="CSRF token mismatch")

    # Verify the HMAC signature (prevents attacker-crafted tokens)
    parts = cookie_token.split(":")
    if len(parts) != 3:
        raise HTTPException(status_code=403, detail="CSRF token invalid")

    payload = f"{parts[0]}:{parts[1]}"
    expected_sig = hmac.new(
        _SECRET.encode(), payload.encode(), hashlib.sha256
    ).hexdigest()[:32]

    if not hmac.compare_digest(parts[2], expected_sig):
        raise HTTPException(status_code=403, detail="CSRF token invalid")

    # Verify token age (max 4 hours)
    try:
        token_age = int(time.time()) - int(parts[1])
        if token_age > 14400:  # 4 hours
            raise HTTPException(status_code=403, detail="CSRF token expired")
    except (ValueError, OverflowError):
        raise HTTPException(status_code=403, detail="CSRF token invalid")


def validate_csrf_token(request: Request) -> None:
    """Validate CSRF from X-CSRF-Token header (for AJAX calls)."""
    _validate_csrf_pair(request.cookies.get("csrf_token"), request.headers.get("X-CSRF-Token"))


def validate_csrf_form(request: Request, form_token: str) -> None:
    """Validate CSRF from form hidden field (for form POST submissions)."""
    _validate_csrf_pair(request.cookies.get("csrf_token"), form_token)
