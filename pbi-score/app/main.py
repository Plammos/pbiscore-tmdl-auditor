"""
PBI Score — Power BI Model Audit SaaS
FastAPI application entry point.
"""
from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # Load .env BEFORE any app imports that read os.environ

from fastapi import FastAPI, HTTPException, Request, Depends, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app import __version__
from app.api.audit import router as audit_router
from app.api.settings import router as settings_router
from app.api.payments import router as payments_router
from app.api.webhooks import router as webhooks_router
from app.api.v1.audit import router as v1_audit_router
from app.api.v1.keys import router as v1_keys_router
from app.api.forum import router as forum_router
from app.auth.router import router as auth_router
from app.auth.dependencies import AuthUser, get_current_user_optional, require_auth
from app.core.csrf import generate_csrf_token
from app.core.database import init_db
from app.core.stripe_client import APP_URL

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

limiter = Limiter(key_func=get_remote_address)

_cookie_secure = os.getenv("COOKIE_SECURE", "true").lower() == "true"
_is_production = os.getenv("ENVIRONMENT", "development") == "production"


def _validate_required_secrets() -> None:
    """Fail fast if critical secrets are missing in production."""
    required = (
        "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY", "SUPABASE_DB_URL",
        "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET",
    )
    missing = [var for var in required if not os.getenv(var)]
    if missing and _is_production:
        raise RuntimeError(f"Missing required secrets for production: {', '.join(missing)}")
    if missing:
        import warnings
        warnings.warn(f"Missing secrets (non-critical in dev): {', '.join(missing)}", stacklevel=2)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    _validate_required_secrets()
    init_db()
    yield
    # Cleanup: dispose DB engine to release connection pool
    from app.core.database import engine
    engine.dispose()


app = FastAPI(
    title="PBI Score",
    description="Audit your Power BI model quality in seconds",
    version=__version__,
    lifespan=lifespan,
    docs_url=None if _is_production else "/docs",
    redoc_url=None if _is_production else "/redoc",
    openapi_url=None if _is_production else "/openapi.json",
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# GZip compression for responses > 500 bytes
app.add_middleware(GZipMiddleware, minimum_size=500)

# CORS
_cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _is_production and not _cors_origins:
    raise RuntimeError("CORS_ORIGINS must be set in production")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-CSRF-Token"],
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        import secrets
        nonce = secrets.token_urlsafe(16)
        request.state.csp_nonce = nonce

        response = await call_next(request)

        # Cache static assets (CSS, JS, images) for 1 day
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "public, max-age=86400"

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        if os.getenv("COOKIE_SECURE", "true").lower() == "true":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
        # NOTE: Using 'unsafe-inline' (without nonce) for script-src because
        # the audit report opens as a blob: URL that inherits the parent's CSP.
        # Per CSP spec, 'unsafe-inline' is IGNORED when a nonce is present,
        # so we cannot use both. Since the app has no user-generated inline
        # scripts, 'unsafe-inline' is an acceptable trade-off here.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' fonts.googleapis.com cdnjs.cloudflare.com; "
            "font-src 'self' fonts.gstatic.com cdnjs.cloudflare.com; "
            "img-src 'self' data: *.supabase.co; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'"
        )
        return response


app.add_middleware(SecurityHeadersMiddleware)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(audit_router, prefix="/api")
app.include_router(settings_router, prefix="/api")
app.include_router(payments_router, prefix="/api")
app.include_router(webhooks_router, prefix="/api")
app.include_router(v1_audit_router, prefix="/api/v1")
app.include_router(v1_keys_router, prefix="/api/v1")
app.include_router(forum_router, prefix="/api/forum")
app.include_router(auth_router)


@app.get("/api/health")
async def health_check():
    return {"status": "ok"}


templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    return templates.TemplateResponse(request, "404.html", {}, status_code=404)


@app.get("/", response_class=HTMLResponse)
async def landing_page(
    request: Request,
    current_user: AuthUser | None = Depends(get_current_user_optional),
):
    csrf_token = generate_csrf_token() if current_user else ""
    response = templates.TemplateResponse(request, "index.html", {
        "version": __version__,
        "user": current_user,
        "csrf_token": csrf_token,
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    if current_user:
        response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@app.get("/audit", response_class=HTMLResponse)
async def upload_page(request: Request, current_user: AuthUser = Depends(require_auth)):
    csrf_token = generate_csrf_token()
    response = templates.TemplateResponse(request, "upload.html", {
        "version": __version__,
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "analyze",
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    response.set_cookie(
        key="csrf_token", value=csrf_token,
        httponly=False, samesite="lax", secure=_cookie_secure, path="/",
    )
    return response


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, current_user: AuthUser = Depends(require_auth)):
    csrf_token = generate_csrf_token()
    response = templates.TemplateResponse(request, "settings.html", {
        "version": __version__,
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "settings",
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    response.set_cookie(
        key="csrf_token", value=csrf_token,
        httponly=False, samesite="lax", secure=_cookie_secure, path="/",
    )
    return response


@app.get("/docs/api", response_class=HTMLResponse)
async def api_docs_page(
    request: Request,
    current_user: AuthUser | None = Depends(get_current_user_optional),
):
    """Public API documentation page."""
    csrf_token = generate_csrf_token() if current_user else ""
    response = templates.TemplateResponse(request, "api_docs.html", {
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "api_docs",
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    if current_user:
        response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@app.get("/api-keys", response_class=HTMLResponse)
@limiter.limit("30/minute")
async def api_keys_page(
    request: Request,
    current_user: AuthUser = Depends(require_auth),
):
    """API Keys management page (Pro/Enterprise only)."""
    csrf_token = generate_csrf_token()
    response = templates.TemplateResponse(request, "api_keys.html", {
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "api_keys",
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    response.set_cookie(
        key="csrf_token", value=csrf_token,
        httponly=False, samesite="lax", secure=_cookie_secure, path="/",
    )
    return response


@app.get("/pricing", response_class=HTMLResponse)
async def pricing_page(
    request: Request,
    current_user: AuthUser | None = Depends(get_current_user_optional),
):
    csrf_token = generate_csrf_token() if current_user else ""
    response = templates.TemplateResponse(request, "pricing.html", {
        "version": __version__,
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "pricing",
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    if current_user:
        response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@app.get("/upload")
async def upload_redirect():
    """Legacy redirect — the upload page lives at /audit."""
    return RedirectResponse(url="/audit", status_code=status.HTTP_301_MOVED_PERMANENTLY)


# ── Forum Page Routes ──

_ADMIN_IDS: set[str] = set(
    uid.strip() for uid in os.getenv("ADMIN_USER_IDS", "").split(",") if uid.strip()
)


@app.get("/community", response_class=HTMLResponse)
async def community_page(
    request: Request,
    current_user: AuthUser | None = Depends(get_current_user_optional),
):
    csrf_token = generate_csrf_token() if current_user else ""
    response = templates.TemplateResponse(request, "forum/index.html", {
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "community",
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    if current_user:
        response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@app.get("/community/new", response_class=HTMLResponse)
async def community_new_post(
    request: Request,
    current_user: AuthUser = Depends(require_auth),
):
    csrf_token = generate_csrf_token()
    response = templates.TemplateResponse(request, "forum/new_post.html", {
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "community",
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@app.get("/community/edit/{post_id}", response_class=HTMLResponse)
async def community_edit_post(
    request: Request,
    post_id: str,
    current_user: AuthUser = Depends(require_auth),
):
    import json as _json
    from app.core.database import get_db as _get_db
    from app.models.forum import ForumPost, ForumPostTag, ForumTag

    db = next(_get_db())
    try:
        post = db.query(ForumPost).filter(
            ForumPost.id == post_id, ForumPost.deleted_at.is_(None)
        ).first()
        if not post:
            raise HTTPException(status_code=404, detail="Post not found")
        if post.author_id != current_user.id and current_user.id not in _ADMIN_IDS:
            raise HTTPException(status_code=403, detail="Not authorized")

        post_tags = (
            db.query(ForumTag)
            .join(ForumPostTag, ForumPostTag.tag_id == ForumTag.id)
            .filter(ForumPostTag.post_id == post.id)
            .all()
        )
        tag_slugs = [t.slug for t in post_tags]
    finally:
        db.close()

    csrf_token = generate_csrf_token()
    response = templates.TemplateResponse(request, "forum/edit_post.html", {
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "community",
        "post": post,
        "post_tags_json": _json.dumps(tag_slugs),
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@app.get("/community/user/{user_id}", response_class=HTMLResponse)
async def community_user_profile(
    request: Request,
    user_id: str,
    current_user: AuthUser | None = Depends(get_current_user_optional),
):
    from sqlalchemy import func as _func
    from app.core.database import get_db as _get_db
    from app.models.forum import ForumComment, ForumPost

    db = next(_get_db())
    try:
        posts = (
            db.query(ForumPost)
            .filter(ForumPost.author_id == user_id, ForumPost.deleted_at.is_(None))
            .order_by(ForumPost.created_at.desc())
            .limit(20)
            .all()
        )
        post_count = db.query(_func.count(ForumPost.id)).filter(
            ForumPost.author_id == user_id, ForumPost.deleted_at.is_(None)
        ).scalar() or 0
        comment_count = db.query(_func.count(ForumComment.id)).filter(
            ForumComment.author_id == user_id, ForumComment.deleted_at.is_(None)
        ).scalar() or 0
        total_votes = db.query(_func.coalesce(_func.sum(ForumPost.vote_score), 0)).filter(
            ForumPost.author_id == user_id, ForumPost.deleted_at.is_(None)
        ).scalar() or 0
    finally:
        db.close()

    # Get user email and plan
    from app.api.forum import _get_author_email
    from app.auth.dependencies import _fetch_plan
    profile_email = _get_author_email(user_id)
    profile_plan = _fetch_plan(user_id)

    csrf_token = generate_csrf_token() if current_user else ""
    response = templates.TemplateResponse(request, "forum/user_profile.html", {
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "community",
        "profile_email": profile_email,
        "profile_plan": profile_plan,
        "posts": posts,
        "post_count": post_count,
        "comment_count": comment_count,
        "total_votes": total_votes,
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    if current_user:
        response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


_FORUM_CATEGORIES = {
    "questions": {"icon": "fa-question-circle", "title": "Questions", "desc": "Ask questions about Power BI modeling, DAX, and audit best practices."},
    "ideas": {"icon": "fa-lightbulb", "title": "Ideas", "desc": "Suggest features and improvements for PBI Score."},
    "bugs": {"icon": "fa-bug", "title": "Bugs", "desc": "Report issues you've found in PBI Score."},
    "articles": {"icon": "fa-newspaper", "title": "Best Practices", "desc": "Tutorials, guides, and knowledge sharing."},
}


async def _render_category_page(
    request: Request,
    category: str,
    current_user: AuthUser | None,
):
    cat_info = _FORUM_CATEGORIES[category]
    csrf_token = generate_csrf_token() if current_user else ""
    response = templates.TemplateResponse(request, "forum/category.html", {
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "community",
        "category": category,
        "category_title": cat_info["title"],
        "category_icon": cat_info["icon"],
        "category_desc": cat_info["desc"],
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    if current_user:
        response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@app.get("/community/questions", response_class=HTMLResponse)
async def community_questions(request: Request, current_user: AuthUser | None = Depends(get_current_user_optional)):
    return await _render_category_page(request, "questions", current_user)

@app.get("/community/ideas", response_class=HTMLResponse)
async def community_ideas(request: Request, current_user: AuthUser | None = Depends(get_current_user_optional)):
    return await _render_category_page(request, "ideas", current_user)

@app.get("/community/bugs", response_class=HTMLResponse)
async def community_bugs(request: Request, current_user: AuthUser | None = Depends(get_current_user_optional)):
    return await _render_category_page(request, "bugs", current_user)

@app.get("/community/articles", response_class=HTMLResponse)
async def community_articles(request: Request, current_user: AuthUser | None = Depends(get_current_user_optional)):
    return await _render_category_page(request, "articles", current_user)


@app.get("/community/{slug}", response_class=HTMLResponse)
async def community_post_detail(
    request: Request,
    slug: str,
    current_user: AuthUser | None = Depends(get_current_user_optional),
):
    from app.core.database import get_db as _get_db
    from app.core.markdown_utils import render_markdown
    from app.models.forum import ForumComment, ForumPost, ForumPostTag, ForumTag
    from app.api.forum import _get_author_email, _email_to_display_name, _email_to_initials, _email_to_avatar_color
    from app.auth.dependencies import _fetch_plan

    db = next(_get_db())
    try:
        # Single round-trip: fetch post + increment view + get tags + comments
        post = db.query(ForumPost).filter(
            ForumPost.slug == slug, ForumPost.deleted_at.is_(None)
        ).first()
        if not post:
            raise HTTPException(status_code=404, detail="Post not found")

        # Batch all DB operations in one commit round-trip
        post.view_count = (post.view_count or 0) + 1
        tags = (
            db.query(ForumTag)
            .join(ForumPostTag, ForumPostTag.tag_id == ForumTag.id)
            .filter(ForumPostTag.post_id == post.id)
            .all()
        )
        comments_raw = (
            db.query(ForumComment)
            .filter(ForumComment.post_id == post.id, ForumComment.deleted_at.is_(None))
            .order_by(ForumComment.is_accepted.desc(), ForumComment.vote_score.desc(), ForumComment.created_at.asc())
            .limit(100)
            .all()
        )
        db.commit()

        # Batch-resolve unique authors (email + plan) — cached after first call
        author_ids = {post.author_id} | {c.author_id for c in comments_raw}
        for aid in author_ids:
            _get_author_email(aid)
            _fetch_plan(aid)

        body_html = render_markdown(post.body)
        author_email = _get_author_email(post.author_id)
        author_plan = _fetch_plan(post.author_id)
        author_display_name = _email_to_display_name(author_email)
        author_initials = _email_to_initials(author_email)
        author_avatar_color = _email_to_avatar_color(author_email)

        comments = []
        for c in comments_raw:
            c_email = _get_author_email(c.author_id)
            comments.append({
                "id": c.id,
                "post_id": c.post_id,
                "author_id": c.author_id,
                "parent_id": c.parent_id,
                "body": c.body,
                "body_html": render_markdown(c.body),
                "is_accepted": c.is_accepted,
                "vote_score": c.vote_score,
                "created_at": c.created_at.isoformat() if c.created_at else "",
                "author_email": c_email,
                "author_display_name": _email_to_display_name(c_email),
                "author_initials": _email_to_initials(c_email),
                "author_avatar_color": _email_to_avatar_color(c_email),
                "author_plan": _fetch_plan(c.author_id),
            })
    finally:
        db.close()

    is_admin = current_user and current_user.id in _ADMIN_IDS
    csrf_token = generate_csrf_token() if current_user else ""

    response = templates.TemplateResponse(request, "forum/post_detail.html", {
        "user": current_user,
        "csrf_token": csrf_token,
        "active_page": "community",
        "post": post,
        "body_html": body_html,
        "author_email": author_email,
        "author_display_name": author_display_name,
        "author_initials": author_initials,
        "author_avatar_color": author_avatar_color,
        "author_plan": author_plan,
        "tags": tags,
        "comments": comments,
        "is_admin": is_admin,
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
    })
    if current_user:
        response.set_cookie(key="csrf_token", value=csrf_token, httponly=False, samesite="lax", secure=_cookie_secure, path="/")
    return response


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots_txt():
    base = APP_URL.rstrip("/")
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Allow: /community\n"
        "Allow: /community/questions\n"
        "Allow: /community/ideas\n"
        "Allow: /community/bugs\n"
        "Allow: /community/articles\n"
        "Disallow: /api/\n"
        "Disallow: /auth/\n"
        "Disallow: /settings\n"
        "Disallow: /audit\n"
        "\n"
        f"Sitemap: {base}/sitemap.xml\n"
    )


@app.get("/sitemap.xml", response_class=PlainTextResponse)
async def sitemap_xml():
    from app.core.database import get_db as _get_db
    from app.models.forum import ForumPost

    base = APP_URL.rstrip("/")
    urls = [f'  <url><loc>{base}/</loc></url>\n']
    urls.append(f'  <url><loc>{base}/community</loc></url>\n')
    for cat in ("questions", "ideas", "bugs", "articles"):
        urls.append(f'  <url><loc>{base}/community/{cat}</loc></url>\n')

    db = next(_get_db())
    try:
        posts = (
            db.query(ForumPost.slug, ForumPost.updated_at)
            .filter(ForumPost.deleted_at.is_(None))
            .filter(~((ForumPost.category == "articles") & (ForumPost.status.in_(["draft", "pending_approval"]))))
            .order_by(ForumPost.created_at.desc())
            .limit(500)
            .all()
        )
        for slug, updated in posts:
            lastmod = updated.strftime("%Y-%m-%d") if updated else ""
            urls.append(f'  <url><loc>{base}/community/{slug}</loc>'
                        f'{"<lastmod>" + lastmod + "</lastmod>" if lastmod else ""}'
                        f'</url>\n')
    finally:
        db.close()

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + ''.join(urls)
        + '</urlset>\n'
    )
