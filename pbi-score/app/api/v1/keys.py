"""API Key management endpoints (dashboard, web-auth)."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.orm import Session

from app.auth.dependencies import AuthUser, require_auth
from app.core.api_keys import generate_api_key, hash_api_key
from app.core.csrf import validate_csrf_token
from app.core.database import get_db
from app.models.api_key import ApiKey

logger = logging.getLogger(__name__)

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)

_API_PLANS = {"pro", "enterprise"}
_MAX_KEYS_PER_USER = 10


def _require_api_plan(user: AuthUser) -> None:
    """Raise 403 if user's plan doesn't allow API access."""
    if user.plan not in _API_PLANS:
        raise HTTPException(
            status_code=403,
            detail="API keys require a Pro or Enterprise plan.",
        )


@router.get("/keys")
@limiter.limit("30/minute")
async def list_keys(
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """List all API keys for the authenticated user."""
    _require_api_plan(user)
    keys = (
        db.query(ApiKey)
        .filter(ApiKey.user_id == user.id)
        .order_by(ApiKey.created_at.desc())
        .all()
    )
    return JSONResponse(content=[k.to_dict() for k in keys])


@router.post("/keys")
@limiter.limit("5/minute")
async def create_key(
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Create a new API key. Returns the raw key ONCE."""
    validate_csrf_token(request)
    _require_api_plan(user)

    # Check key limit (count active keys for this user)
    from sqlalchemy import func
    count = db.query(func.count(ApiKey.id)).filter(
        ApiKey.user_id == user.id, ApiKey.is_active == True  # noqa: E712
    ).scalar()
    if count >= _MAX_KEYS_PER_USER:
        raise HTTPException(status_code=400, detail=f"Maximum {_MAX_KEYS_PER_USER} active keys allowed.")

    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        body = {}

    raw_name = str(body.get("name") or "API Key")
    import html as html_module
    import re
    # Strip control characters
    name = re.sub(r'[\x00-\x1f\x7f]', '', raw_name)
    # Collapse whitespace and trim
    name = re.sub(r'\s+', ' ', name).strip()[:100]
    # HTML-escape for safe rendering (defense-in-depth)
    name = html_module.escape(name)
    if not name:
        name = "API Key"

    raw_key, prefix = generate_api_key()
    from datetime import timedelta
    default_expiry = datetime.now(timezone.utc) + timedelta(days=90)
    key = ApiKey(
        user_id=user.id,
        key_hash=hash_api_key(raw_key),
        key_prefix=prefix,
        name=name,
        expires_at=default_expiry,
    )
    db.add(key)
    db.commit()
    db.refresh(key)

    return JSONResponse(
        content={"raw_key": raw_key, "key": key.to_dict()},
        status_code=201,
    )


@router.delete("/keys/{key_id}")
@limiter.limit("10/minute")
async def revoke_key(
    key_id: str,
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Revoke (deactivate) an API key."""
    validate_csrf_token(request)
    key = db.query(ApiKey).filter(
        ApiKey.id == key_id, ApiKey.user_id == user.id
    ).first()
    if not key:
        raise HTTPException(status_code=404, detail="API key not found.")

    key.is_active = False
    key.revoked_at = datetime.now(timezone.utc)
    db.commit()

    return JSONResponse(content={"ok": True})


@router.post("/keys/{key_id}/delete")
@limiter.limit("10/minute")
async def delete_key(
    key_id: str,
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Permanently delete a revoked API key."""
    validate_csrf_token(request)
    key = db.query(ApiKey).filter(
        ApiKey.id == key_id, ApiKey.user_id == user.id
    ).first()
    if not key:
        raise HTTPException(status_code=404, detail="API key not found.")
    if key.is_active:
        raise HTTPException(status_code=400, detail="Cannot delete an active key. Revoke it first.")

    try:
        db.delete(key)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Failed to delete API key %s: %s", key_id, exc)
        raise HTTPException(status_code=500, detail="Failed to delete key.")

    return JSONResponse(content={"ok": True})
