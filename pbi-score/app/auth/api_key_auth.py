"""API Key authentication dependency for CI/CD endpoints."""
from __future__ import annotations

import logging
from datetime import datetime, timezone, timedelta

from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth.dependencies import AuthUser
from app.core.api_keys import verify_api_key
from app.models.api_key import ApiKey

logger = logging.getLogger(__name__)

# Plans allowed to use API
_API_ALLOWED_PLANS = {"pro", "enterprise"}

# Monthly audit limits per plan
_MONTHLY_LIMITS = {"pro": 500, "enterprise": 5000}


def _fetch_plan_for_api(user_id: str) -> str:
    """Fetch user plan from Supabase. Same logic as dependencies._fetch_plan."""
    from app.auth.dependencies import _fetch_plan
    return _fetch_plan(user_id)


_AUTH_ERROR_MSG = "Invalid or missing API key."


def require_api_key(request: Request, db: Session) -> AuthUser:
    """Authenticate via API Key in Authorization header.

    Returns AuthUser if key is valid and plan allows API access.
    Raises HTTPException(401) if key is invalid/missing.
    Raises HTTPException(403) if plan doesn't allow API access.
    """
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_AUTH_ERROR_MSG,
        )

    raw_key = auth_header[7:]  # Strip "Bearer "

    if not raw_key.startswith("sk_live_"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_AUTH_ERROR_MSG,
        )

    # Find matching key by prefix (narrows hash checks), only active keys
    prefix = raw_key[:12]
    candidates = (
        db.query(ApiKey)
        .filter(ApiKey.key_prefix == prefix, ApiKey.is_active == True)  # noqa: E712
        .all()
    )

    matched_key: ApiKey | None = None
    for candidate in candidates:
        if verify_api_key(raw_key, candidate.key_hash):
            matched_key = candidate
            break

    if matched_key is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_AUTH_ERROR_MSG,
        )

    # Check expiration
    exp = matched_key.expires_at
    if exp and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp and exp < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key has expired.",
        )

    # Check plan
    plan = _fetch_plan_for_api(matched_key.user_id)
    if plan not in _API_ALLOWED_PLANS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API access requires a Pro or Enterprise plan.",
        )

    # Update usage tracking (atomic increment to prevent lost updates)
    from sqlalchemy import update as sql_update
    now = datetime.now(timezone.utc)

    # Reset counter if past reset date (30-day window)
    reset_at = matched_key.usage_reset_at
    if reset_at and reset_at.tzinfo is None:
        reset_at = reset_at.replace(tzinfo=timezone.utc)
    if reset_at and now >= reset_at + timedelta(days=30):
        db.execute(
            sql_update(ApiKey)
            .where(ApiKey.id == matched_key.id)
            .values(usage_count=1, last_used_at=now, usage_reset_at=now)
        )
        db.commit()
    else:
        # Enforce monthly usage quota
        monthly_limit = _MONTHLY_LIMITS.get(plan, 0)
        if monthly_limit and matched_key.usage_count >= monthly_limit:
            raise HTTPException(
                status_code=429,
                detail=f"Monthly API usage limit exceeded ({monthly_limit} audits/month for {plan} plan).",
            )

        db.execute(
            sql_update(ApiKey)
            .where(ApiKey.id == matched_key.id)
            .values(
                usage_count=ApiKey.usage_count + 1,
                last_used_at=now,
            )
        )
        db.commit()

    return AuthUser(
        id=matched_key.user_id,
        email="",  # Not available from API key alone
        plan=plan,
    )
