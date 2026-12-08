"""Auth router — login, register, logout, forgot password (Supabase Auth)."""
from __future__ import annotations

import logging
import os
import re

from fastapi import APIRouter, Form, HTTPException, Request, status
from supabase_auth.errors import AuthApiError, AuthRetryableError, AuthWeakPasswordError
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path
from slowapi import Limiter
from slowapi.util import get_remote_address

from sqlalchemy import text as sa_text

from app.core.csrf import generate_csrf_token, validate_csrf_form
from app.core.database import engine
from app.core.supabase_client import supabase, supabase_admin

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _mask_email(email: str) -> str:
    """Mask email for logging: 'user@example.com' -> 'u***@e***'"""
    if not email or "@" not in email:
        return "***"
    local, domain = email.rsplit("@", 1)
    return f"{local[0]}***@{domain[0]}***"
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

limiter = Limiter(key_func=get_remote_address)
router = APIRouter(prefix="/auth", tags=["auth"])

logger = logging.getLogger(__name__)
_cookie_secure = os.getenv("COOKIE_SECURE", "true").lower() == "true"

COOKIE_OPTS = {
    "httponly": True,
    "samesite": "lax",
    "secure": _cookie_secure,
    "max_age": 1800,  # 30 min
}

REFRESH_COOKIE_OPTS = {
    "httponly": True,
    "samesite": "lax",
    "secure": _cookie_secure,
    "max_age": 60 * 60 * 24 * 7,  # 7 days
}


def _set_auth_cookies(response, session) -> None:
    """Set access + refresh token cookies on a response."""
    response.set_cookie(key="access_token", value=session.access_token, **COOKIE_OPTS)
    if session.refresh_token:
        response.set_cookie(key="refresh_token", value=session.refresh_token, **REFRESH_COOKIE_OPTS)


def _validate_password(password: str) -> str | None:
    """Return error message if password is weak, or None if OK."""
    if len(password) < 8 or len(password) > 128:
        return "Password must be between 8 and 128 characters."
    if not re.search(r'[A-Z]', password):
        return "Password must contain at least one uppercase letter."
    if not re.search(r'[a-z]', password):
        return "Password must contain at least one lowercase letter."
    if not re.search(r'\d', password):
        return "Password must contain at least one number."
    return None


# ─── Safe message whitelist (prevents XSS via query params) ──────────────────
SAFE_MESSAGES = {
    "invalid_link": "Invalid or expired link. Please try again.",
    "link_expired": "Link expired or already used. Please try again.",
    "verify_failed": "Could not verify your account. Please try again.",
    "session_expired": "Session expired. Please request a new reset link.",
    "password_reset": "Password reset successfully. Please sign in.",
    "registered": "Registration successful! Check your email to confirm.",
    "oauth_failed": "Authentication failed. Please try again.",
}

# Messages that represent errors (shown in red), all others are success (green)
_ERROR_MESSAGES = {"invalid_link", "link_expired", "verify_failed", "session_expired", "oauth_failed"}


# ─── GET pages ────────────────────────────────────────────────────────────────

@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, message: str | None = None):
    safe_msg = SAFE_MESSAGES.get(message) if message else None
    is_error = message in _ERROR_MESSAGES
    csrf_token = generate_csrf_token()
    response = templates.TemplateResponse(request, "auth/login.html", {
        "error": safe_msg if is_error else None,
        "message": safe_msg if not is_error else None,
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
        "csrf_token": csrf_token,
    })
    response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    csrf_token = generate_csrf_token()
    response = templates.TemplateResponse(request, "auth/register.html", {
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
        "csrf_token": csrf_token,
    })
    response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@router.get("/forgot-password", response_class=HTMLResponse)
async def forgot_password_page(request: Request):
    csrf_token = generate_csrf_token()
    response = templates.TemplateResponse(request, "auth/forgot_password.html", {
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
        "csrf_token": csrf_token,
    })
    response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@router.get("/reset-password", response_class=HTMLResponse)
async def reset_password_page(request: Request):
    csrf_token = generate_csrf_token()
    response = templates.TemplateResponse(
        request, "auth/reset_password.html", {
            "csp_nonce": getattr(request.state, "csp_nonce", ""),
            "csrf_token": csrf_token,
        }
    )
    response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@router.get("/callback")
@limiter.limit("10/minute")
async def auth_callback(request: Request, code: str = "", type: str = ""):
    """Exchange Supabase auth code for session (email confirm / password reset)."""
    if not code or not supabase:
        return RedirectResponse(
            url="/auth/login?message=invalid_link",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    try:
        resp = supabase.auth.exchange_code_for_session({"auth_code": code})
    except Exception as e:
        logger.warning("Auth callback failed: %s", e)
        return RedirectResponse(
            url="/auth/login?message=link_expired",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    if not resp.session:
        return RedirectResponse(
            url="/auth/login?message=verify_failed",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    if type == "recovery":
        redirect = RedirectResponse(
            url="/auth/reset-password", status_code=status.HTTP_303_SEE_OTHER
        )
    else:
        redirect = RedirectResponse(url="/audit", status_code=status.HTTP_303_SEE_OTHER)

    _set_auth_cookies(redirect, resp.session)
    return redirect


@router.get("/login/azure")
@limiter.limit("10/minute")
async def login_with_azure(request: Request):
    """Initiate Microsoft Azure OAuth login via Supabase."""
    if not supabase:
        return RedirectResponse(
            url="/auth/login?message=oauth_failed",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    try:
        resp = supabase.auth.sign_in_with_oauth({
            "provider": "azure",
            "options": {
                "scopes": "email",
                "redirect_to": str(request.base_url).rstrip("/") + "/auth/callback",
            },
        })
    except Exception as e:
        logger.warning("Azure OAuth initiation failed: %s", e)
        return RedirectResponse(
            url="/auth/login?message=oauth_failed",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return RedirectResponse(url=resp.url, status_code=status.HTTP_303_SEE_OTHER)


# ─── POST actions ─────────────────────────────────────────────────────────────

@router.post("/login")
@limiter.limit("5/minute")
async def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    csrf_token: str = Form(""),
):
    _nonce = getattr(request.state, "csp_nonce", "")
    try:
        validate_csrf_form(request, csrf_token)
    except HTTPException:
        return templates.TemplateResponse(
            request, "auth/login.html",
            {"error": "Invalid request. Please try again.", "csrf_token": "", "csp_nonce": _nonce},
            status_code=403,
        )
    if not supabase:
        return templates.TemplateResponse(
            request, "auth/login.html",
            {"error": "Authentication service unavailable.", "csp_nonce": _nonce},
            status_code=503,
        )

    try:
        response = supabase.auth.sign_in_with_password(
            {"email": email, "password": password}
        )
    except Exception as e:
        logger.warning("Login failed for %s: %s", _mask_email(email), type(e).__name__)
        return templates.TemplateResponse(
            request, "auth/login.html",
            {"error": "Invalid email or password.", "csp_nonce": _nonce},
            status_code=401,
        )

    if not response.session:
        return templates.TemplateResponse(
            request, "auth/login.html",
            {"error": "Invalid email or password.", "csp_nonce": _nonce},
            status_code=401,
        )

    redirect = RedirectResponse(url="/audit", status_code=status.HTTP_303_SEE_OTHER)
    _set_auth_cookies(redirect, response.session)
    return redirect


@router.post("/register")
@limiter.limit("5/minute")
async def register(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    csrf_token: str = Form(""),
):
    _nonce = getattr(request.state, "csp_nonce", "")
    try:
        validate_csrf_form(request, csrf_token)
    except HTTPException:
        return templates.TemplateResponse(
            request, "auth/register.html",
            {"error": "Invalid request. Please try again.", "csrf_token": "", "csp_nonce": _nonce},
            status_code=403,
        )
    if password != confirm_password:
        return templates.TemplateResponse(
            request, "auth/register.html",
            {"error": "Passwords do not match.", "csp_nonce": _nonce},
            status_code=400,
        )

    pw_error = _validate_password(password)
    if pw_error:
        return templates.TemplateResponse(
            request, "auth/register.html",
            {"error": pw_error, "csp_nonce": _nonce},
            status_code=400,
        )

    if not supabase:
        return templates.TemplateResponse(
            request, "auth/register.html",
            {"error": "Authentication service unavailable.", "csp_nonce": _nonce},
            status_code=503,
        )

    try:
        response = supabase.auth.sign_up({"email": email, "password": password})
    except AuthWeakPasswordError:
        error_msg = "Password does not meet security requirements."
    except AuthRetryableError:
        error_msg = "Connection error. Please check your internet and try again."
    except AuthApiError as e:
        if e.code == "user_already_exists":
            error_msg = "This email is already registered. Try signing in instead."
        elif e.code in ("over_request_rate_limit", "over_email_send_rate_limit"):
            error_msg = "Too many attempts. Please wait a few minutes."
        else:
            logger.warning("Registration failed for %s: %s (code=%s)", _mask_email(email), e.message, e.code)
            error_msg = "Registration failed. Please try again later."
    except Exception as e:
        logger.warning("Registration failed for %s: %s", _mask_email(email), type(e).__name__)
        error_msg = "Registration failed. Please try again later."
    else:
        if not response.session:
            # Email confirmation required — show success message
            return templates.TemplateResponse(
                request, "auth/register.html",
                {"success": "Check your email to confirm your account.", "csp_nonce": _nonce},
            )

        redirect = RedirectResponse(url="/audit", status_code=status.HTTP_303_SEE_OTHER)
        _set_auth_cookies(redirect, response.session)
        return redirect

    return templates.TemplateResponse(
        request, "auth/register.html",
        {"error": error_msg, "csp_nonce": _nonce},
        status_code=400,
    )


@router.post("/logout")
async def logout(request: Request, csrf_token: str = Form("")):
    try:
        validate_csrf_form(request, csrf_token)
    except HTTPException:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    # Invalidate session server-side so the access_token can't be reused
    access_token = request.cookies.get("access_token")
    if access_token and supabase_admin:
        try:
            supabase_admin.auth.admin.sign_out(access_token, scope="local")
        except Exception as e:
            logger.debug("Server-side sign_out failed: %s", type(e).__name__)

    response = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie("access_token", path="/", samesite="lax", secure=_cookie_secure)
    response.delete_cookie("refresh_token", path="/", samesite="lax", secure=_cookie_secure)
    return response


@router.post("/forgot-password")
@limiter.limit("3/minute")
async def forgot_password(
    request: Request,
    email: str = Form(...),
    csrf_token: str = Form(""),
):
    _nonce = getattr(request.state, "csp_nonce", "")
    try:
        validate_csrf_form(request, csrf_token)
    except HTTPException:
        return templates.TemplateResponse(
            request, "auth/forgot_password.html",
            {"error": "Invalid request. Please try again.", "csrf_token": "", "csp_nonce": _nonce},
            status_code=403,
        )

    if supabase:
        try:
            # Check if user exists before sending reset email
            with engine.connect() as conn:
                row = conn.execute(
                    sa_text(
                        "SELECT 1 FROM auth.users WHERE email = :email LIMIT 1"
                    ),
                    {"email": email},
                ).fetchone()

            if not row:
                return templates.TemplateResponse(
                    request, "auth/forgot_password.html",
                    {
                        "error": "No account found with this email address.",
                        "csp_nonce": _nonce,
                    },
                )

            redirect_url = (
                str(request.base_url).rstrip("/") + "/auth/callback"
            )
            supabase.auth.reset_password_email(
                email, options={"redirect_to": redirect_url}
            )
        except Exception:
            pass

    return templates.TemplateResponse(
        request, "auth/forgot_password.html",
        {
            "success": "We sent a reset link to your email. Check your inbox.",
            "csp_nonce": _nonce,
        },
    )


@router.post("/reset-password")
@limiter.limit("5/minute")
async def reset_password(
    request: Request,
    password: str = Form(...),
    confirm_password: str = Form(...),
    csrf_token: str = Form(""),
):
    """Reset password using the session established by /auth/callback."""
    _nonce = getattr(request.state, "csp_nonce", "")
    try:
        validate_csrf_form(request, csrf_token)
    except HTTPException:
        return templates.TemplateResponse(
            request, "auth/reset_password.html",
            {"error": "Invalid request. Please try again.", "csrf_token": "", "csp_nonce": _nonce},
            status_code=403,
        )
    if password != confirm_password:
        return templates.TemplateResponse(
            request, "auth/reset_password.html",
            {"error": "Passwords do not match.", "csp_nonce": _nonce},
            status_code=400,
        )

    pw_error = _validate_password(password)
    if pw_error:
        return templates.TemplateResponse(
            request, "auth/reset_password.html",
            {"error": pw_error, "csp_nonce": _nonce},
            status_code=400,
        )

    access_token = request.cookies.get("access_token")
    if not access_token or not supabase_admin:
        return RedirectResponse(
            url="/auth/login?message=session_expired",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    try:
        # Get user from the session token
        user_response = supabase_admin.auth.get_user(access_token)
        if not user_response.user:
            raise ValueError("No user found")

        # Update password via admin API
        supabase_admin.auth.admin.update_user_by_id(
            str(user_response.user.id), {"password": password}
        )
    except Exception as e:
        logger.warning("Password reset failed: %s", type(e).__name__)
        return templates.TemplateResponse(
            request, "auth/reset_password.html",
            {"error": "Reset failed. The link may have expired. Please request a new one.", "csp_nonce": _nonce},
            status_code=400,
        )

    # Clear session cookies and redirect to login
    redirect = RedirectResponse(
        url="/auth/login?message=password_reset",
        status_code=status.HTTP_303_SEE_OTHER,
    )
    redirect.delete_cookie("access_token", path="/", samesite="lax", secure=_cookie_secure)
    redirect.delete_cookie("refresh_token", path="/", samesite="lax", secure=_cookie_secure)
    return redirect
