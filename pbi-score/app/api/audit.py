"""
Audit API — PBI Score
Handles file upload and audit processing.
"""
from __future__ import annotations

import asyncio
import logging
from fastapi import APIRouter, Depends, Request, UploadFile, File, Form, HTTPException
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.auth.dependencies import AuthUser, require_auth
from app.core.csrf import validate_csrf_token
from app.core.supabase_client import supabase_admin  # noqa: F401 — patched in tests
from fastapi.responses import JSONResponse, HTMLResponse

from app.core.file_handler import (
    UploadSession,
    ALLOWED_EXTENSIONS,
    BLOCKED_EXTENSIONS,
    MAX_INDIVIDUAL_FILE_SIZE,
    MAX_UPLOAD_SIZE,
)
from app.engine.audit import run_audit, result_to_dict, AuditResult
from app.reporter.html import render_report
from app.core.database import get_db
from app.models.audit_profile import AuditProfile

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)
logger = logging.getLogger(__name__)


async def _process_upload(
    files: list[UploadFile],
    model_name: str | None = None,
    profile_id: str | None = None,
    user_id: str | None = None,
) -> AuditResult:
    """Shared upload processing logic."""
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")

    # Load config from profile if provided (in thread to avoid blocking event loop)
    audit_config: dict | None = None
    if profile_id and user_id:
        def _load_config():
            db = next(get_db())
            try:
                profile = (
                    db.query(AuditProfile)
                    .filter(AuditProfile.id == profile_id, AuditProfile.user_id == user_id)
                    .first()
                )
                return profile.config if profile else None
            finally:
                db.close()

        audit_config = await asyncio.to_thread(_load_config)

    rejected: list[dict] = []

    with UploadSession() as session:
        file_count = 0
        total_size = 0
        for upload_file in files:
            if not upload_file.filename:
                continue

            ext = "." + upload_file.filename.rsplit(".", 1)[-1].lower() if "." in upload_file.filename else ""

            if ext in BLOCKED_EXTENSIONS:
                rejected.append({"file": upload_file.filename, "reason": "blocked_extension"})
                continue

            if ext not in ALLOWED_EXTENSIONS:
                rejected.append({"file": upload_file.filename, "reason": "unsupported_extension"})
                continue

            # Stream-read with size limit to prevent OOM
            chunks = []
            size = 0
            too_large = False
            while True:
                chunk = await upload_file.read(64 * 1024)  # 64KB chunks
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_INDIVIDUAL_FILE_SIZE:
                    too_large = True
                    break
                chunks.append(chunk)

            if too_large:
                rejected.append({"file": upload_file.filename, "reason": "too_large"})
                continue

            content = b"".join(chunks)
            total_size += len(content)
            if total_size > MAX_UPLOAD_SIZE:
                raise HTTPException(status_code=413, detail="Total upload size exceeds limit")

            session.write_file(upload_file.filename, content)
            file_count += 1

        if file_count == 0:
            if rejected:
                names = ", ".join(r["file"] for r in rejected[:5])
                suffix = f" (+{len(rejected) - 5} more)" if len(rejected) > 5 else ""
                raise HTTPException(
                    status_code=400,
                    detail=f"No valid TMDL metadata files found. "
                           f"The following data files were blocked: {names}{suffix}. "
                           f"PBI Score only analyzes .tmdl metadata from the definition/ folder."
                )
            raise HTTPException(
                status_code=400,
                detail="No valid TMDL files found in upload"
            )

        definition_path = session.find_definition_folder()
        if definition_path is None:
            raise HTTPException(
                status_code=400,
                detail="Could not find a valid Power BI model structure. "
                       "Please upload a folder containing model.tmdl and/or a tables/ directory."
            )

        try:
            result = await asyncio.to_thread(run_audit, definition_path, config=audit_config)
            if result is None:
                raise HTTPException(status_code=422, detail="Audit produced no results. Check the uploaded files.")
            if model_name and model_name.strip():
                import html as html_module
                result.report_name = html_module.escape(model_name.strip()[:200])
            return result
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Audit failed: %s", e, exc_info=True)
            raise HTTPException(status_code=500, detail="Audit processing failed. Please try again.")


def _check_content_length(request: Request) -> None:
    """Reject requests that declare a Content-Length exceeding MAX_UPLOAD_SIZE."""
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=413, detail="Upload too large")


@router.post("/audit")
@limiter.limit("10/hour")
async def audit_model(
    request: Request,
    files: list[UploadFile] = File(...),
    model_name: str | None = Form(None, max_length=200),
    profile_id: str | None = Form(None),
    _user: AuthUser = Depends(require_auth),
):
    """Process uploaded TMDL files and return audit results as JSON."""
    _check_content_length(request)
    validate_csrf_token(request)
    if len(files) > 500:
        raise HTTPException(status_code=400, detail="Too many files (max 500)")
    result = await _process_upload(files, model_name, profile_id, _user.id)
    return JSONResponse(content=result_to_dict(result))


@router.post("/audit/report")
@limiter.limit("10/hour")
async def audit_report(
    request: Request,
    files: list[UploadFile] = File(...),
    model_name: str | None = Form(None, max_length=200),
    profile_id: str | None = Form(None),
    _user: AuthUser = Depends(require_auth),
):
    """Process uploaded TMDL files and return a full HTML report."""
    _check_content_length(request)
    validate_csrf_token(request)
    if len(files) > 500:
        raise HTTPException(status_code=400, detail="Too many files (max 500)")
    result = await _process_upload(files, model_name, profile_id, _user.id)
    html = render_report(result)
    return HTMLResponse(content=html)
