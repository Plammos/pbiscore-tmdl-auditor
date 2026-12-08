"""
Settings API — PBI Score
Profile CRUD, export/import for audit configuration profiles.
"""
from __future__ import annotations

import json
import logging
import re
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File
from fastapi.responses import JSONResponse, StreamingResponse
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.orm import Session
from io import BytesIO

from app.auth.dependencies import AuthUser, require_auth
from app.core.csrf import validate_csrf_token
from app.core.database import get_db
from app.models.audit_profile import (
    AuditProfile,
    DEFAULT_CATEGORIES,
    DEFAULT_NAMING_PREFIXES,
    _default_config,
)

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)
logger = logging.getLogger(__name__)

# Plan-based profile limits
_PLAN_MAX_PROFILES = {
    "free": 1,
    "pro": 10,
    "enterprise": 50,
}


def _sanitize_profile_name(raw: str) -> str:
    """Strip control chars and collapse whitespace. Max 100 chars."""
    cleaned = re.sub(r'[\x00-\x1f\x7f]', '', str(raw))
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned[:100] or "New Profile"


def _max_profiles_for_plan(plan: str) -> int:
    return _PLAN_MAX_PROFILES.get(plan, 1)


_MAX_PROFILES_QUERY = 50  # safety cap on profile list queries


def _get_user_profiles(db: Session, user_id: str) -> list[AuditProfile]:
    return (
        db.query(AuditProfile)
        .filter(AuditProfile.user_id == user_id)
        .order_by(AuditProfile.created_at)
        .limit(_MAX_PROFILES_QUERY)
        .all()
    )


def _get_profile_or_404(db: Session, profile_id: str, user_id: str) -> AuditProfile:
    profile = (
        db.query(AuditProfile)
        .filter(AuditProfile.id == profile_id, AuditProfile.user_id == user_id)
        .first()
    )
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


def _validate_config(config: dict) -> dict:
    """Validate and sanitize a config dict, filling missing fields with defaults."""
    clean = _default_config()

    cats = config.get("categories")
    if isinstance(cats, dict):
        for key in DEFAULT_CATEGORIES:
            if key in cats and isinstance(cats[key], bool):
                clean["categories"][key] = cats[key]
        # Enforce dependency: governance requires dax
        if not clean["categories"]["dax"]:
            clean["categories"]["governance"] = False

    prefixes = config.get("naming_prefixes")
    if isinstance(prefixes, dict):
        for key in DEFAULT_NAMING_PREFIXES:
            if key in prefixes:
                val = str(prefixes[key]).strip()
                if val:
                    clean["naming_prefixes"][key] = val
                # blank → keep default (already set)

    # Quality gate (CI/CD) — optional config block
    qg = config.get("quality_gate")
    if isinstance(qg, dict):
        clean_qg: dict = {"enabled": bool(qg.get("enabled", False))}
        try:
            if "min_overall_score" in qg and qg["min_overall_score"] is not None:
                clean_qg["min_overall_score"] = max(0, min(100, int(qg["min_overall_score"])))
        except (ValueError, TypeError):
            pass
        try:
            if "max_critical_violations" in qg and qg["max_critical_violations"] is not None:
                clean_qg["max_critical_violations"] = max(0, int(qg["max_critical_violations"]))
        except (ValueError, TypeError):
            pass
        try:
            if "max_high_violations" in qg and qg["max_high_violations"] is not None:
                clean_qg["max_high_violations"] = max(0, int(qg["max_high_violations"]))
        except (ValueError, TypeError):
            pass
        clean["quality_gate"] = clean_qg

    return clean


# ── List profiles ──
@router.get("/settings/profiles")
@limiter.limit("30/minute")
async def list_profiles(request: Request, user: AuthUser = Depends(require_auth), db: Session = Depends(get_db)):
    profiles = _get_user_profiles(db, user.id)
    return JSONResponse(content=[p.to_dict() for p in profiles])


# ── Get single profile ──
@router.get("/settings/profiles/{profile_id}")
@limiter.limit("30/minute")
async def get_profile(
    profile_id: str,
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    profile = _get_profile_or_404(db, profile_id, user.id)
    return JSONResponse(content=profile.to_dict())


# ── Create profile ──
@router.post("/settings/profiles")
@limiter.limit("10/minute")
async def create_profile(
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    validate_csrf_token(request)
    existing = _get_user_profiles(db, user.id)
    max_profiles = _max_profiles_for_plan(user.plan)
    if len(existing) >= max_profiles:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum of {max_profiles} profiles reached. Upgrade your plan or delete one before creating a new one.",
        )

    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        body = {}

    name = _sanitize_profile_name(body.get("name", "New Profile"))
    config = _validate_config(body.get("config", {}))
    is_default = bool(body.get("is_default", False))

    profile = AuditProfile(
        user_id=user.id,
        name=name,
        config=config,
        is_default=False,
    )
    db.add(profile)

    if is_default or len(existing) == 0:
        # First profile or explicitly default — set as default
        for p in existing:
            p.is_default = False
        profile.is_default = True

    db.commit()
    db.refresh(profile)
    return JSONResponse(content=profile.to_dict(), status_code=201)


# ── Update profile ──
@router.put("/settings/profiles/{profile_id}")
@limiter.limit("10/minute")
async def update_profile(
    profile_id: str,
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    validate_csrf_token(request)
    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        body = {}

    profile = _get_profile_or_404(db, profile_id, user.id)

    if "name" in body:
        profile.name = _sanitize_profile_name(body["name"])
    if "config" in body:
        profile.config = _validate_config(body["config"])

    db.commit()
    db.refresh(profile)
    return JSONResponse(content=profile.to_dict())


# ── Delete profile ──
@router.delete("/settings/profiles/{profile_id}")
@limiter.limit("10/minute")
async def delete_profile(
    profile_id: str,
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    validate_csrf_token(request)
    profile = _get_profile_or_404(db, profile_id, user.id)

    if profile.is_default:
        raise HTTPException(
            status_code=400,
            detail="Cannot delete the default profile. Set another profile as default first.",
        )

    all_profiles = _get_user_profiles(db, user.id)
    if len(all_profiles) <= 1:
        raise HTTPException(
            status_code=400,
            detail="Cannot delete the only profile.",
        )

    db.delete(profile)
    db.commit()
    return JSONResponse(content={"ok": True})


# ── Set as default ──
@router.post("/settings/profiles/{profile_id}/default")
@limiter.limit("10/minute")
async def set_default(
    profile_id: str,
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    validate_csrf_token(request)
    profile = _get_profile_or_404(db, profile_id, user.id)
    all_profiles = _get_user_profiles(db, user.id)
    for p in all_profiles:
        p.is_default = p.id == profile.id
    db.commit()
    return JSONResponse(content={"ok": True})


# ── Reset to defaults ──
@router.post("/settings/profiles/{profile_id}/reset")
@limiter.limit("10/minute")
async def reset_profile(
    profile_id: str,
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    validate_csrf_token(request)
    profile = _get_profile_or_404(db, profile_id, user.id)
    profile.config = _default_config()
    db.commit()
    db.refresh(profile)
    return JSONResponse(content=profile.to_dict())


# ── Export profile as JSON download ──
@router.get("/settings/profiles/{profile_id}/export")
@limiter.limit("10/minute")
async def export_profile(
    profile_id: str,
    request: Request,
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    profile = _get_profile_or_404(db, profile_id, user.id)
    export_data = {
        "pbi_score_profile": True,
        "version": "1.0",
        "name": profile.name,
        "config": profile.config,
    }
    content = json.dumps(export_data, indent=2, ensure_ascii=False)
    buffer = BytesIO(content.encode("utf-8"))
    safe_name = re.sub(r'[^a-zA-Z0-9_-]', '', profile.name.lower().replace(' ', '-'))[:50]
    filename = f"pbi-score-profile-{safe_name or 'export'}.json"
    return StreamingResponse(
        buffer,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Import profile from JSON ──
@router.post("/settings/profiles/import")
@limiter.limit("5/minute")
async def import_profile(
    request: Request,
    file: UploadFile = File(...),
    user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    validate_csrf_token(request)
    existing = _get_user_profiles(db, user.id)
    max_profiles = _max_profiles_for_plan(user.plan)
    if len(existing) >= max_profiles:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum of {max_profiles} profiles reached. Upgrade your plan or delete one before importing.",
        )

    # Validate file extension and content type
    if file.filename and not file.filename.lower().endswith(".json"):
        raise HTTPException(status_code=400, detail="Only .json files are accepted")
    if file.content_type and file.content_type not in ("application/json", "application/octet-stream"):
        raise HTTPException(status_code=400, detail="Invalid file type. Only JSON files are accepted")

    # Read with size limit (100KB max for profile JSON)
    MAX_PROFILE_SIZE = 100 * 1024
    raw = await file.read(MAX_PROFILE_SIZE + 1)
    if len(raw) > MAX_PROFILE_SIZE:
        raise HTTPException(status_code=413, detail="Profile file too large (max 100KB)")

    try:
        data = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON file")

    if not isinstance(data, dict) or not data.get("pbi_score_profile"):
        raise HTTPException(
            status_code=400,
            detail="Not a valid PBI Score profile file. Missing 'pbi_score_profile' marker.",
        )

    name = _sanitize_profile_name(data.get("name", "Imported Profile"))
    config = _validate_config(data.get("config", {}))

    profile = AuditProfile(
        user_id=user.id,
        name=name,
        config=config,
        is_default=False,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return JSONResponse(content=profile.to_dict(), status_code=201)


# ── Get system defaults (for frontend reference) ──
@router.get("/settings/defaults")
@limiter.limit("30/minute")
async def get_defaults(request: Request, user: AuthUser = Depends(require_auth)):
    return JSONResponse(content={
        "categories": DEFAULT_CATEGORIES,
        "naming_prefixes": DEFAULT_NAMING_PREFIXES,
    })
