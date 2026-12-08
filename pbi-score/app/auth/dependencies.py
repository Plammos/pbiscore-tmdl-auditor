"""FastAPI dependencies for Supabase authentication."""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass

from fastapi import Cookie, HTTPException, Request, Response, status

from supabase import AuthApiError, AuthRetryableError

from app.core.supabase_client import supabase, supabase_admin

logger = logging.getLogger(__name__)

_cookie_secure = os.getenv("COOKIE_SECURE", "true").lower() == "true"


@dataclass
class AuthUser:
    """Lightweight user object populated from Supabase auth + profiles."""

    id: str
    email: str
    plan: str = "free"


_plan_cache: dict[str, tuple[str, float]] = {}
_PLAN_CACHE_TTL = 60  # Reduced from 300s to 60s for faster plan change propagation
_PLAN_CACHE_MAX_SIZE = 1000  # Bounded to prevent memory exhaustion
_plan_cache_lock = __import__("threading").Lock()


def _fetch_plan(user_id: str) -> str:
    """Fetch the user's plan from profiles table (cached 60s, bounded)."""
    now = time.monotonic()

    # Check cache (thread-safe read)
    cached = _plan_cache.get(user_id)
    if cached and (now - cached[1]) < _PLAN_CACHE_TTL:
        return cached[0]

    plan = "free"
    try:
        profile = (
            supabase_admin.table("profiles")
            .select("plan")
            .eq("id", user_id)
            .single()
            .execute()
        )
        if profile.data:
            plan = profile.data.get("plan", "free")
    except Exception as e:
        logger.warning("Failed to fetch profile plan: %s", type(e).__name__)
        # On failure, return cached value if available (even if stale)
        if cached:
            return cached[0]

    # Evict oldest entries if cache is full
    with _plan_cache_lock:
        if len(_plan_cache) >= _PLAN_CACHE_MAX_SIZE:
            oldest_key = min(_plan_cache, key=lambda k: _plan_cache[k][1])
            del _plan_cache[oldest_key]
        _plan_cache[user_id] = (plan, now)

    return plan


def invalidate_plan_cache(user_id: str) -> None:
    """Invalidate cached plan for a user (call on plan change webhook)."""
    _plan_cache.pop(user_id, None)


def get_current_user_optional(
    request: Request,
    response: Response,
    access_token: str | None = Cookie(default=None),
    refresh_token: str | None = Cookie(default=None),
) -> AuthUser | None:
    """Return current user or None if not authenticated."""
    if not supabase_admin:
        return None
    if not access_token and not refresh_token:
        return None

    user = None

    # Try access_token first
    if access_token:
        try:
            result = supabase_admin.auth.get_user(access_token)
            user = result.user
        except (AuthApiError, AuthRetryableError, ConnectionError, TimeoutError) as e:
            logger.debug("Access token validation failed: %s", type(e).__name__)

    # If access_token failed, try refreshing with refresh_token
    if not user and refresh_token and supabase:
        try:
            refreshed = supabase.auth.refresh_session(refresh_token)
            if refreshed.session and refreshed.user:
                user = refreshed.user
                # Set renewed cookies on the response
                response.set_cookie(
                    key="access_token",
                    value=refreshed.session.access_token,
                    httponly=True,
                    samesite="lax",
                    secure=_cookie_secure,
                    max_age=1800,
                )
                if refreshed.session.refresh_token:
                    response.set_cookie(
                        key="refresh_token",
                        value=refreshed.session.refresh_token,
                        httponly=True,
                        samesite="lax",
                        secure=_cookie_secure,
                        max_age=60 * 60 * 24 * 7,
                    )
        except (AuthApiError, AuthRetryableError, ConnectionError, TimeoutError) as e:
            logger.warning("Session refresh failed: %s", type(e).__name__)

    if not user:
        return None

    plan = _fetch_plan(str(user.id))
    return AuthUser(id=str(user.id), email=user.email or "", plan=plan)


def require_auth(
    request: Request,
    response: Response,
    access_token: str | None = Cookie(default=None),
    refresh_token: str | None = Cookie(default=None),
) -> AuthUser:
    """Require authenticated user — redirect to /auth/login if not."""
    user = get_current_user_optional(request, response, access_token, refresh_token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Location": "/auth/login"},
        )
    return user
