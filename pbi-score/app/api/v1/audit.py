"""API v1 audit endpoint for CI/CD pipelines."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.orm import Session

from app.auth.api_key_auth import require_api_key
from app.auth.dependencies import AuthUser
from app.core.database import get_db
from app.engine.audit import result_to_dict
from app.engine.quality_gate import evaluate_quality_gate
from app.engine.sarif import audit_result_to_sarif
from app.models.audit_profile import AuditProfile
from app.reporter.html import render_report

# Reuse the upload processing logic from the web endpoint
from app.api.audit import _process_upload, _check_content_length

logger = logging.getLogger(__name__)

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)

__version__ = "1.0.0"


def _get_api_user(
    request: Request,
    db: Session = Depends(get_db),
) -> AuthUser:
    """Dependency that authenticates via API Key."""
    return require_api_key(request, db)


@router.get("/health")
async def health():
    """Health check — no auth required."""
    return {"status": "ok", "api": "v1"}


@router.post("/audit")
@limiter.limit("50/hour")
async def audit_v1(
    request: Request,
    files: list[UploadFile] = File(...),
    format: str = Form("json"),
    model_name: str | None = Form(None, max_length=200),
    profile_id: str | None = Form(None),
    user: AuthUser = Depends(_get_api_user),
    db: Session = Depends(get_db),
):
    """Run audit on uploaded TMDL files. Returns JSON, SARIF, or HTML."""
    _check_content_length(request)

    if len(files) > 500:
        raise HTTPException(status_code=400, detail="Too many files (max 500)")

    if format not in ("json", "sarif", "html"):
        raise HTTPException(status_code=400, detail=f"Invalid format: {format}. Use: json, sarif, html")

    # Run the audit (reuse existing upload processing)
    result = await _process_upload(files, model_name, profile_id, user.id)

    # Evaluate quality gate
    audit_config: dict = {}
    if profile_id:
        profile = db.query(AuditProfile).filter(
            AuditProfile.id == profile_id,
            AuditProfile.user_id == user.id,
        ).first()
        if profile:
            audit_config = profile.config or {}

    quality_gate = evaluate_quality_gate(result, audit_config)

    if format == "sarif":
        sarif = audit_result_to_sarif(result)
        return JSONResponse(content=sarif)

    if format == "html":
        html = render_report(result)
        return HTMLResponse(content=html)

    # Default: JSON with quality gate
    data = result_to_dict(result)
    data["quality_gate"] = quality_gate
    return JSONResponse(content=data)
