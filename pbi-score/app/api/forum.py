"""
Forum API — PBI Score Community
Posts, comments, votes, tags, and image upload endpoints.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, File
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.auth.dependencies import AuthUser, get_current_user_optional, require_auth
from app.core.csrf import validate_csrf_token
from app.core.database import get_db
from app.core.markdown_utils import render_markdown
from app.core.slugify import generate_slug
from app.core.supabase_client import supabase_admin
from app.models.forum import (
    ForumComment,
    ForumImage,
    ForumPost,
    ForumPostTag,
    ForumTag,
    ForumVote,
)

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)
logger = logging.getLogger(__name__)

# ── Admin check ──
_ADMIN_IDS: set[str] = set(
    uid.strip() for uid in os.getenv("ADMIN_USER_IDS", "").split(",") if uid.strip()
)


def _require_admin(user: AuthUser) -> None:
    if user.id not in _ADMIN_IDS:
        raise HTTPException(status_code=403, detail="Admin access required")


# ── Rate limiting constants ──
_POST_LIMITS = {"free": 10, "pro": 20, "enterprise": 20}
_COMMENT_LIMITS = {"free": 30, "pro": 50, "enterprise": 50}
_NEW_ACCOUNT_DAYS = 7
_NEW_ACCOUNT_POST_LIMIT = 3
_NEW_ACCOUNT_COMMENT_LIMIT = 10
_NEW_ACCOUNT_COOLDOWN_SECS = 120
_NEW_ACCOUNT_MAX_LINKS = 2
_UPLOAD_SIZE_BYTES = {
    "free": 5 * 1024 * 1024,
    "pro": 10 * 1024 * 1024,
    "enterprise": 10 * 1024 * 1024,
}
_NEW_ACCOUNT_UPLOAD_SIZE = 2 * 1024 * 1024
_ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
_MIME_MAGIC = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG": "image/png",
    b"GIF8": "image/gif",
    b"RIFF": "image/webp",  # RIFF....WEBP
}

_VALID_CATEGORIES = {"questions", "ideas", "bugs", "articles"}
_VALID_STATUSES = {
    "open", "confirmed", "resolved", "closed",
    "em_analise", "planejado", "implementado",
    "draft", "pending_approval", "published",
}
_POSTS_PER_PAGE = 20
_COMMENTS_PER_PAGE = 50


# ── Helpers ──

def _get_account_created_at(user_id: str) -> datetime | None:
    """Fetch user creation date from Supabase auth."""
    if not supabase_admin:
        return None
    try:
        result = (
            supabase_admin.table("profiles")
            .select("created_at")
            .eq("id", user_id)
            .single()
            .execute()
        )
        if result.data and result.data.get("created_at"):
            return datetime.fromisoformat(result.data["created_at"].replace("Z", "+00:00"))
    except Exception:
        logger.debug("Could not fetch account creation date for %s", user_id)
    return None


def _is_new_account(user_id: str) -> bool:
    created_at = _get_account_created_at(user_id)
    if not created_at:
        return False
    return (datetime.now(timezone.utc) - created_at).days < _NEW_ACCOUNT_DAYS


def _count_today(db: Session, model, user_id: str) -> int:
    """Count records created today by a user."""
    start_of_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return (
        db.query(func.count(model.id))
        .filter(model.author_id == user_id, model.created_at >= start_of_day)
        .scalar()
    ) or 0


def _check_post_rate_limit(user: AuthUser, db: Session) -> None:
    is_new = _is_new_account(user.id)
    limit = _NEW_ACCOUNT_POST_LIMIT if is_new else _POST_LIMITS.get(user.plan, 10)
    count = _count_today(db, ForumPost, user.id)
    if count >= limit:
        raise HTTPException(status_code=429, detail="Daily post limit reached")

    if is_new:
        last_post = (
            db.query(ForumPost)
            .filter(ForumPost.author_id == user.id)
            .order_by(ForumPost.created_at.desc())
            .first()
        )
        if last_post and last_post.created_at:
            elapsed = (datetime.now(timezone.utc) - last_post.created_at).total_seconds()
            if elapsed < _NEW_ACCOUNT_COOLDOWN_SECS:
                raise HTTPException(status_code=429, detail="Please wait before posting again")


def _check_comment_rate_limit(user: AuthUser, db: Session) -> None:
    is_new = _is_new_account(user.id)
    limit = _NEW_ACCOUNT_COMMENT_LIMIT if is_new else _COMMENT_LIMITS.get(user.plan, 30)
    count = _count_today(db, ForumComment, user.id)
    if count >= limit:
        raise HTTPException(status_code=429, detail="Daily comment limit reached")

    if is_new:
        last_comment = (
            db.query(ForumComment)
            .filter(ForumComment.author_id == user.id)
            .order_by(ForumComment.created_at.desc())
            .first()
        )
        if last_comment and last_comment.created_at:
            elapsed = (datetime.now(timezone.utc) - last_comment.created_at).total_seconds()
            if elapsed < _NEW_ACCOUNT_COOLDOWN_SECS:
                raise HTTPException(status_code=429, detail="Please wait before commenting again")


def _check_link_limit(body: str, user_id: str) -> None:
    if _is_new_account(user_id):
        link_count = len(re.findall(r'https?://', body))
        if link_count > _NEW_ACCOUNT_MAX_LINKS:
            raise HTTPException(
                status_code=400,
                detail=f"New accounts can include at most {_NEW_ACCOUNT_MAX_LINKS} links per post",
            )


def _validate_honeypot(request_body: dict) -> None:
    if request_body.get("website"):
        raise HTTPException(status_code=400, detail="Invalid submission")


_email_cache: dict[str, tuple[str, float]] = {}
_EMAIL_CACHE_TTL = 300  # 5 minutes

def _get_author_email(user_id: str) -> str:
    """Fetch author email from Supabase for display (cached 5min)."""
    import time as _time
    now = _time.monotonic()
    cached = _email_cache.get(user_id)
    if cached and (now - cached[1]) < _EMAIL_CACHE_TTL:
        return cached[0]

    if not supabase_admin:
        return "unknown"
    try:
        resp = supabase_admin.auth.admin.get_user_by_id(user_id)
        if resp and resp.user:
            email = resp.user.email or "unknown"
            _email_cache[user_id] = (email, now)
            if len(_email_cache) > 500:
                oldest = min(_email_cache, key=lambda k: _email_cache[k][1])
                _email_cache.pop(oldest, None)
            return email
    except Exception:
        pass
    return "unknown"


_AVATAR_COLORS = [
    "#2563EB", "#7C3AED", "#DC2626", "#D97706",
    "#059669", "#0891B2", "#DB2777", "#4F46E5",
]


def _email_to_display_name(email: str) -> str:
    """Extract display name from email (part before @, humanized)."""
    if not email or email == "unknown":
        return "Anonymous"
    local = email.split("@")[0]
    return local.replace(".", " ").replace("_", " ").replace("-", " ").title()


def _email_to_initials(email: str) -> str:
    """Get 2-letter initials from email."""
    name = _email_to_display_name(email)
    if name == "Anonymous":
        return "AN"
    parts = name.split()
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return name[:2].upper()


def _email_to_avatar_color(email: str) -> str:
    """Deterministic avatar color from email hash."""
    h = hashlib.md5(email.encode(), usedforsecurity=False).hexdigest()
    return _AVATAR_COLORS[int(h[:8], 16) % len(_AVATAR_COLORS)]


def _enrich_post(post: ForumPost, db: Session, current_user_id: str | None = None) -> dict:
    """Convert post to dict with author info and user vote (full, for detail view)."""
    data = post.to_dict()
    email = _get_author_email(post.author_id)
    data["author_email"] = email
    data["author_display_name"] = _email_to_display_name(email)
    data["author_initials"] = _email_to_initials(email)
    data["author_avatar_color"] = _email_to_avatar_color(email)
    data["body_html"] = render_markdown(post.body)

    # Tags
    tag_rows = (
        db.query(ForumTag)
        .join(ForumPostTag, ForumPostTag.tag_id == ForumTag.id)
        .filter(ForumPostTag.post_id == post.id)
        .all()
    )
    data["tags"] = [t.to_dict() for t in tag_rows]

    # Current user's vote
    data["user_vote"] = 0
    if current_user_id:
        vote = (
            db.query(ForumVote)
            .filter(ForumVote.post_id == post.id, ForumVote.user_id == current_user_id)
            .first()
        )
        if vote:
            data["user_vote"] = vote.value

    return data


def _enrich_posts_batch(
    posts: list[ForumPost], db: Session, current_user_id: str | None = None
) -> list[dict]:
    """Batch-enrich posts for list view — no markdown, bulk queries."""
    if not posts:
        return []

    post_ids = [p.id for p in posts]
    author_ids = list({p.author_id for p in posts})

    # Batch: tags for all posts in one query
    tag_rows = (
        db.query(ForumPostTag.post_id, ForumTag)
        .join(ForumTag, ForumTag.id == ForumPostTag.tag_id)
        .filter(ForumPostTag.post_id.in_(post_ids))
        .all()
    )
    tags_by_post: dict[str, list[dict]] = {}
    for post_id, tag in tag_rows:
        tags_by_post.setdefault(post_id, []).append(tag.to_dict())

    # Batch: current user's votes in one query
    votes_by_post: dict[str, int] = {}
    if current_user_id:
        vote_rows = (
            db.query(ForumVote)
            .filter(ForumVote.post_id.in_(post_ids), ForumVote.user_id == current_user_id)
            .all()
        )
        for v in vote_rows:
            votes_by_post[v.post_id] = v.value

    # Batch: author emails (uses in-memory cache, but pre-warm all at once)
    emails: dict[str, str] = {}
    for aid in author_ids:
        emails[aid] = _get_author_email(aid)

    result = []
    for p in posts:
        data = p.to_dict()
        email = emails.get(p.author_id, "unknown")
        data["author_email"] = email
        data["author_display_name"] = _email_to_display_name(email)
        data["author_initials"] = _email_to_initials(email)
        data["author_avatar_color"] = _email_to_avatar_color(email)
        data["tags"] = tags_by_post.get(p.id, [])
        data["user_vote"] = votes_by_post.get(p.id, 0)
        result.append(data)

    return result


# ═══════════════════════════════════════════════════════════════
# POSTS
# ═══════════════════════════════════════════════════════════════

@router.get("/posts")
@limiter.limit("60/minute")
async def list_posts(
    request: Request,
    category: str | None = Query(None),
    tag: str | None = Query(None),
    status: str | None = Query(None),
    q: str | None = Query(None, max_length=200),
    sort: str = Query("newest", pattern="^(newest|top|oldest|activity)$"),
    page: int = Query(1, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: AuthUser | None = Depends(get_current_user_optional),
):
    """List/search forum posts (paginated)."""
    query = db.query(ForumPost).filter(ForumPost.deleted_at.is_(None))

    if category and category in _VALID_CATEGORIES:
        query = query.filter(ForumPost.category == category)

    # Articles: only show published (unless admin)
    if category == "articles":
        if not current_user or current_user.id not in _ADMIN_IDS:
            query = query.filter(ForumPost.status == "published")
    else:
        # Hide draft/pending articles from mixed listing
        query = query.filter(
            ~((ForumPost.category == "articles") & (ForumPost.status.in_(["draft", "pending_approval"])))
        )

    if status and status in _VALID_STATUSES:
        query = query.filter(ForumPost.status == status)

    if tag:
        query = query.join(ForumPostTag, ForumPostTag.post_id == ForumPost.id).join(
            ForumTag, ForumTag.id == ForumPostTag.tag_id
        ).filter(ForumTag.slug == tag)

    if q:
        query = query.filter(
            text("to_tsvector('english', forum_posts.title || ' ' || forum_posts.body) "
                 "@@ plainto_tsquery('english', :q)")
        ).params(q=q)

    # Sort: pinned posts always first
    if sort == "top":
        query = query.order_by(ForumPost.pinned.desc(), ForumPost.vote_score.desc(), ForumPost.created_at.desc())
    elif sort == "oldest":
        query = query.order_by(ForumPost.pinned.desc(), ForumPost.created_at.asc())
    elif sort == "activity":
        query = query.order_by(ForumPost.pinned.desc(), ForumPost.last_activity_at.desc())
    else:
        query = query.order_by(ForumPost.pinned.desc(), ForumPost.created_at.desc())

    total = query.count()
    offset = (page - 1) * _POSTS_PER_PAGE
    posts = query.offset(offset).limit(_POSTS_PER_PAGE).all()

    user_id = current_user.id if current_user else None

    return JSONResponse(
        {
            "posts": _enrich_posts_batch(posts, db, user_id),
            "total": total,
            "page": page,
            "pages": max(1, (total + _POSTS_PER_PAGE - 1) // _POSTS_PER_PAGE),
        },
        headers={"Cache-Control": "public, max-age=15, stale-while-revalidate=30"},
    )


@router.get("/posts/{slug}")
@limiter.limit("60/minute")
async def get_post(
    request: Request,
    slug: str,
    db: Session = Depends(get_db),
    current_user: AuthUser | None = Depends(get_current_user_optional),
):
    """Get a single post by slug with comments."""
    post = (
        db.query(ForumPost)
        .filter(ForumPost.slug == slug, ForumPost.deleted_at.is_(None))
        .first()
    )
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    # Increment view count
    post.view_count = (post.view_count or 0) + 1
    db.commit()

    user_id = current_user.id if current_user else None
    data = _enrich_post(post, db, user_id)

    # Load comments (threaded: top-level first, then replies)
    comments = (
        db.query(ForumComment)
        .filter(ForumComment.post_id == post.id, ForumComment.deleted_at.is_(None))
        .order_by(ForumComment.is_accepted.desc(), ForumComment.vote_score.desc(), ForumComment.created_at.asc())
        .limit(_COMMENTS_PER_PAGE)
        .all()
    )

    enriched_comments = []
    for c in comments:
        cd = c.to_dict()
        cd["author_email"] = _get_author_email(c.author_id)
        cd["body_html"] = render_markdown(c.body)
        cd["user_vote"] = 0
        if user_id:
            cv = (
                db.query(ForumVote)
                .filter(ForumVote.comment_id == c.id, ForumVote.user_id == user_id)
                .first()
            )
            if cv:
                cd["user_vote"] = cv.value
        enriched_comments.append(cd)

    data["comments"] = enriched_comments
    return JSONResponse(data)


@router.post("/posts")
@limiter.limit("30/minute")
async def create_post(
    request: Request,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Create a new forum post."""
    validate_csrf_token(request)
    body = await request.json()
    _validate_honeypot(body)
    _check_post_rate_limit(current_user, db)

    title = str(body.get("title", "")).strip()
    if not (5 <= len(title) <= 200):
        raise HTTPException(status_code=400, detail="Title must be 5-200 characters")

    content = str(body.get("body", "")).strip()
    if not (10 <= len(content) <= 50000):
        raise HTTPException(status_code=400, detail="Body must be 10-50000 characters")

    category = str(body.get("category", "")).strip()
    if category not in _VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail=f"Category must be one of: {', '.join(_VALID_CATEGORIES)}")

    # Ideas: only Pro/Enterprise can post
    if category == "ideas" and current_user.plan == "free":
        raise HTTPException(status_code=403, detail="Upgrade to Pro to post ideas")

    _check_link_limit(content, current_user.id)

    # Determine initial status
    if category == "articles":
        initial_status = "draft"
    else:
        initial_status = "open"

    slug = generate_slug(title)

    post = ForumPost(
        author_id=current_user.id,
        category=category,
        title=title,
        slug=slug,
        body=content,
        status=initial_status,
    )
    db.add(post)
    db.flush()  # get post.id for tags

    # Handle tags
    tag_slugs = body.get("tags", [])
    if isinstance(tag_slugs, list):
        for ts in tag_slugs[:5]:  # max 5 tags per post
            tag = db.query(ForumTag).filter(ForumTag.slug == str(ts).strip()).first()
            if tag:
                db.add(ForumPostTag(post_id=post.id, tag_id=tag.id))

    db.commit()
    db.refresh(post)

    return JSONResponse({"post": post.to_dict()}, status_code=201)


@router.put("/posts/{post_id}")
@limiter.limit("10/minute")
async def update_post(
    request: Request,
    post_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Edit own post."""
    validate_csrf_token(request)
    post = (
        db.query(ForumPost)
        .filter(ForumPost.id == post_id, ForumPost.deleted_at.is_(None))
        .first()
    )
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    # Allow author or admin
    if post.author_id != current_user.id and current_user.id not in _ADMIN_IDS:
        raise HTTPException(status_code=403, detail="Not authorized")

    if post.locked and current_user.id not in _ADMIN_IDS:
        raise HTTPException(status_code=403, detail="Post is locked")

    body = await request.json()

    title = body.get("title")
    if title is not None:
        title = str(title).strip()
        if not (5 <= len(title) <= 200):
            raise HTTPException(status_code=400, detail="Title must be 5-200 characters")
        post.title = title

    content = body.get("body")
    if content is not None:
        content = str(content).strip()
        if not (10 <= len(content) <= 50000):
            raise HTTPException(status_code=400, detail="Body must be 10-50000 characters")
        _check_link_limit(content, current_user.id)
        post.body = content

    # Update tags if provided
    tag_slugs = body.get("tags")
    if isinstance(tag_slugs, list):
        db.query(ForumPostTag).filter(ForumPostTag.post_id == post.id).delete()
        for ts in tag_slugs[:5]:
            tag = db.query(ForumTag).filter(ForumTag.slug == str(ts).strip()).first()
            if tag:
                db.add(ForumPostTag(post_id=post.id, tag_id=tag.id))

    db.commit()
    db.refresh(post)

    return JSONResponse({"post": post.to_dict()})


@router.delete("/posts/{post_id}")
@limiter.limit("10/minute")
async def delete_post(
    request: Request,
    post_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Soft-delete a post (admin only)."""
    validate_csrf_token(request)
    _require_admin(current_user)

    post = db.query(ForumPost).filter(ForumPost.id == post_id, ForumPost.deleted_at.is_(None)).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    post.deleted_at = datetime.now(timezone.utc)
    db.commit()
    return JSONResponse({"detail": "Post deleted"})


@router.post("/posts/{post_id}/vote")
@limiter.limit("30/minute")
async def vote_post(
    request: Request,
    post_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Upvote (+1) or downvote (-1) a post. Vote 0 to remove."""
    validate_csrf_token(request)
    body = await request.json()
    value = body.get("value", 0)

    post = db.query(ForumPost).filter(ForumPost.id == post_id, ForumPost.deleted_at.is_(None)).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    if post.author_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot vote on own post")

    existing = (
        db.query(ForumVote)
        .filter(ForumVote.post_id == post_id, ForumVote.user_id == current_user.id)
        .first()
    )

    if value == 0:
        # Remove vote
        if existing:
            db.delete(existing)
    elif value in (1, -1):
        if existing:
            existing.value = value
        else:
            db.add(ForumVote(user_id=current_user.id, post_id=post_id, value=value))
    else:
        raise HTTPException(status_code=400, detail="Value must be -1, 0, or 1")

    db.commit()
    db.refresh(post)

    return JSONResponse({"vote_score": post.vote_score})


@router.post("/posts/{post_id}/pin")
@limiter.limit("10/minute")
async def pin_post(
    request: Request,
    post_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Pin/unpin a post (admin only)."""
    validate_csrf_token(request)
    _require_admin(current_user)

    post = db.query(ForumPost).filter(ForumPost.id == post_id, ForumPost.deleted_at.is_(None)).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    post.pinned = not post.pinned
    db.commit()
    return JSONResponse({"pinned": post.pinned})


@router.post("/posts/{post_id}/lock")
@limiter.limit("10/minute")
async def lock_post(
    request: Request,
    post_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Lock/unlock a post (admin only)."""
    validate_csrf_token(request)
    _require_admin(current_user)

    post = db.query(ForumPost).filter(ForumPost.id == post_id, ForumPost.deleted_at.is_(None)).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    post.locked = not post.locked
    db.commit()
    return JSONResponse({"locked": post.locked})


@router.post("/posts/{post_id}/status")
@limiter.limit("10/minute")
async def change_status(
    request: Request,
    post_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Change post status (admin only)."""
    validate_csrf_token(request)
    _require_admin(current_user)

    body = await request.json()
    new_status = str(body.get("status", "")).strip()
    if new_status not in _VALID_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status: {new_status}")

    post = db.query(ForumPost).filter(ForumPost.id == post_id, ForumPost.deleted_at.is_(None)).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    post.status = new_status
    db.commit()
    return JSONResponse({"status": post.status})


@router.post("/posts/{post_id}/approve")
@limiter.limit("10/minute")
async def approve_article(
    request: Request,
    post_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Approve a pending article (admin only)."""
    validate_csrf_token(request)
    _require_admin(current_user)

    post = db.query(ForumPost).filter(
        ForumPost.id == post_id,
        ForumPost.category == "articles",
        ForumPost.deleted_at.is_(None),
    ).first()
    if not post:
        raise HTTPException(status_code=404, detail="Article not found")

    if post.status not in ("draft", "pending_approval"):
        raise HTTPException(status_code=400, detail="Article is not pending approval")

    post.status = "published"
    db.commit()
    return JSONResponse({"status": "published"})


# ═══════════════════════════════════════════════════════════════
# COMMENTS
# ═══════════════════════════════════════════════════════════════

@router.post("/posts/{post_id}/comments")
@limiter.limit("30/minute")
async def create_comment(
    request: Request,
    post_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Create a comment on a post."""
    validate_csrf_token(request)

    post = db.query(ForumPost).filter(ForumPost.id == post_id, ForumPost.deleted_at.is_(None)).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post.locked and current_user.id not in _ADMIN_IDS:
        raise HTTPException(status_code=403, detail="Post is locked")

    _check_comment_rate_limit(current_user, db)

    body = await request.json()
    _validate_honeypot(body)

    content = str(body.get("body", "")).strip()
    if not (1 <= len(content) <= 10000):
        raise HTTPException(status_code=400, detail="Comment must be 1-10000 characters")

    _check_link_limit(content, current_user.id)

    parent_id = body.get("parent_id")
    if parent_id:
        parent = db.query(ForumComment).filter(
            ForumComment.id == parent_id,
            ForumComment.post_id == post_id,
            ForumComment.deleted_at.is_(None),
        ).first()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent comment not found")

    comment = ForumComment(
        post_id=post_id,
        author_id=current_user.id,
        parent_id=parent_id,
        body=content,
    )
    db.add(comment)
    post.comment_count = (post.comment_count or 0) + 1
    post.last_activity_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(comment)

    result = comment.to_dict()
    result["author_email"] = current_user.email
    result["author_display_name"] = _email_to_display_name(current_user.email)
    result["author_initials"] = _email_to_initials(current_user.email)
    result["author_avatar_color"] = _email_to_avatar_color(current_user.email)
    result["body_html"] = render_markdown(comment.body)
    result["user_vote"] = 0

    return JSONResponse({"comment": result}, status_code=201)


@router.put("/comments/{comment_id}")
@limiter.limit("10/minute")
async def update_comment(
    request: Request,
    comment_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Edit own comment."""
    validate_csrf_token(request)

    comment = (
        db.query(ForumComment)
        .filter(ForumComment.id == comment_id, ForumComment.deleted_at.is_(None))
        .first()
    )
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    if comment.author_id != current_user.id and current_user.id not in _ADMIN_IDS:
        raise HTTPException(status_code=403, detail="Not authorized")

    body = await request.json()
    content = str(body.get("body", "")).strip()
    if not (1 <= len(content) <= 10000):
        raise HTTPException(status_code=400, detail="Comment must be 1-10000 characters")

    _check_link_limit(content, current_user.id)
    comment.body = content
    db.commit()
    db.refresh(comment)

    return JSONResponse({"comment": comment.to_dict()})


@router.delete("/comments/{comment_id}")
@limiter.limit("10/minute")
async def delete_comment(
    request: Request,
    comment_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Soft-delete a comment (admin only)."""
    validate_csrf_token(request)
    _require_admin(current_user)

    comment = db.query(ForumComment).filter(
        ForumComment.id == comment_id, ForumComment.deleted_at.is_(None)
    ).first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    comment.deleted_at = datetime.now(timezone.utc)

    # Recalculate last_activity_at for the parent post
    post = db.query(ForumPost).filter(ForumPost.id == comment.post_id).first()
    if post:
        post.comment_count = max(0, (post.comment_count or 0) - 1)
        latest_comment = (
            db.query(func.max(ForumComment.created_at))
            .filter(ForumComment.post_id == post.id, ForumComment.deleted_at.is_(None),
                    ForumComment.id != comment_id)
            .scalar()
        )
        post.last_activity_at = latest_comment or post.updated_at or post.created_at

    db.commit()
    return JSONResponse({"detail": "Comment deleted"})


@router.post("/comments/{comment_id}/vote")
@limiter.limit("30/minute")
async def vote_comment(
    request: Request,
    comment_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Vote on a comment."""
    validate_csrf_token(request)
    body = await request.json()
    value = body.get("value", 0)

    comment = db.query(ForumComment).filter(
        ForumComment.id == comment_id, ForumComment.deleted_at.is_(None)
    ).first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    if comment.author_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot vote on own comment")

    existing = (
        db.query(ForumVote)
        .filter(ForumVote.comment_id == comment_id, ForumVote.user_id == current_user.id)
        .first()
    )

    if value == 0:
        if existing:
            db.delete(existing)
    elif value in (1, -1):
        if existing:
            existing.value = value
        else:
            db.add(ForumVote(user_id=current_user.id, comment_id=comment_id, value=value))
    else:
        raise HTTPException(status_code=400, detail="Value must be -1, 0, or 1")

    db.commit()
    db.refresh(comment)

    return JSONResponse({"vote_score": comment.vote_score})


@router.post("/comments/{comment_id}/accept")
@limiter.limit("10/minute")
async def accept_answer(
    request: Request,
    comment_id: str,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Accept a comment as the answer (post author only, Q&A posts)."""
    validate_csrf_token(request)

    comment = db.query(ForumComment).filter(
        ForumComment.id == comment_id, ForumComment.deleted_at.is_(None)
    ).first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    post = db.query(ForumPost).filter(ForumPost.id == comment.post_id).first()
    if not post or post.category != "questions":
        raise HTTPException(status_code=400, detail="Only question posts can have accepted answers")

    if post.author_id != current_user.id and current_user.id not in _ADMIN_IDS:
        raise HTTPException(status_code=403, detail="Only the post author can accept answers")

    # Unaccept any previously accepted answer
    db.query(ForumComment).filter(
        ForumComment.post_id == post.id, ForumComment.is_accepted == True
    ).update({"is_accepted": False})

    # Toggle: if the same comment was already accepted, we just unaccepted it
    if not comment.is_accepted:
        comment.is_accepted = True
        post.has_accepted_answer = True
        post.status = "resolved"
    else:
        post.has_accepted_answer = False
        post.status = "open"

    db.commit()

    return JSONResponse({
        "is_accepted": comment.is_accepted,
        "has_accepted_answer": post.has_accepted_answer,
    })


# ═══════════════════════════════════════════════════════════════
# TAGS
# ═══════════════════════════════════════════════════════════════

@router.get("/tags")
@limiter.limit("30/minute")
async def list_tags(
    request: Request,
    db: Session = Depends(get_db),
):
    """List all tags ordered by usage."""
    tags = db.query(ForumTag).order_by(ForumTag.usage_count.desc()).all()
    return JSONResponse({"tags": [t.to_dict() for t in tags]})


@router.post("/tags")
@limiter.limit("10/minute")
async def create_tag(
    request: Request,
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Create a new tag (admin only)."""
    validate_csrf_token(request)
    _require_admin(current_user)

    body = await request.json()
    name = str(body.get("name", "")).strip()
    if not (1 <= len(name) <= 50):
        raise HTTPException(status_code=400, detail="Tag name must be 1-50 characters")

    slug = re.sub(r"[^\w\s-]", "", name.lower())
    slug = re.sub(r"[\s_]+", "-", slug).strip("-")

    existing = db.query(ForumTag).filter((ForumTag.name == name) | (ForumTag.slug == slug)).first()
    if existing:
        raise HTTPException(status_code=409, detail="Tag already exists")

    tag = ForumTag(name=name, slug=slug)
    db.add(tag)
    db.commit()
    db.refresh(tag)

    return JSONResponse({"tag": tag.to_dict()}, status_code=201)


# ═══════════════════════════════════════════════════════════════
# COMMUNITY HOME — stats, top authors, announcements
# ═══════════════════════════════════════════════════════════════


@router.get("/categories/stats")
async def category_stats(db: Session = Depends(get_db)):
    """Post counts per category for the community home page."""
    rows = (
        db.query(ForumPost.category, func.count(ForumPost.id))
        .filter(ForumPost.deleted_at.is_(None))
        .group_by(ForumPost.category)
        .all()
    )
    counts = {cat: 0 for cat in _VALID_CATEGORIES}
    for cat, count in rows:
        if cat in counts:
            counts[cat] = count
    return JSONResponse(
        {"categories": counts},
        headers={"Cache-Control": "public, max-age=60, stale-while-revalidate=120"},
    )


@router.get("/authors/top")
async def top_authors(db: Session = Depends(get_db)):
    """Top 5 authors by total votes received on their posts."""
    rows = (
        db.query(
            ForumPost.author_id,
            func.sum(ForumPost.vote_score).label("total_votes"),
            func.count(ForumPost.id).label("post_count"),
        )
        .filter(ForumPost.deleted_at.is_(None))
        .group_by(ForumPost.author_id)
        .order_by(func.sum(ForumPost.vote_score).desc())
        .limit(5)
        .all()
    )
    authors = []
    for author_id, total_votes, post_count in rows:
        email = _get_author_email(author_id)
        authors.append({
            "author_id": author_id,
            "display_name": _email_to_display_name(email),
            "initials": _email_to_initials(email),
            "avatar_color": _email_to_avatar_color(email),
            "total_votes": total_votes or 0,
            "post_count": post_count or 0,
        })
    return JSONResponse(
        {"authors": authors},
        headers={"Cache-Control": "public, max-age=120, stale-while-revalidate=300"},
    )


@router.get("/announcements")
async def announcements(db: Session = Depends(get_db)):
    """Pinned posts for sidebar announcements."""
    posts = (
        db.query(ForumPost)
        .filter(ForumPost.pinned.is_(True), ForumPost.deleted_at.is_(None))
        .order_by(ForumPost.created_at.desc())
        .limit(5)
        .all()
    )
    items = [
        {
            "id": p.id,
            "title": p.title,
            "slug": p.slug,
            "category": p.category,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in posts
    ]
    return JSONResponse(
        {"announcements": items},
        headers={"Cache-Control": "public, max-age=60, stale-while-revalidate=120"},
    )


# ═══════════════════════════════════════════════════════════════
# IMAGES
# ═══════════════════════════════════════════════════════════════

@router.post("/images")
@limiter.limit("10/minute")
async def upload_image(
    request: Request,
    file: UploadFile = File(...),
    current_user: AuthUser = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Upload an image for use in forum posts."""
    validate_csrf_token(request)

    if not supabase_admin:
        raise HTTPException(status_code=503, detail="Storage not available")

    # Determine max size
    is_new = _is_new_account(current_user.id)
    max_size = _NEW_ACCOUNT_UPLOAD_SIZE if is_new else _UPLOAD_SIZE_BYTES.get(current_user.plan, 5 * 1024 * 1024)

    # Read file
    file_bytes = await file.read()
    if len(file_bytes) > max_size:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Max {max_size // (1024 * 1024)}MB for your account",
        )

    # Validate MIME type by magic bytes
    mime_type = None
    for magic, mtype in _MIME_MAGIC.items():
        if file_bytes[:len(magic)] == magic:
            mime_type = mtype
            break

    if not mime_type or mime_type not in _ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=400, detail="Only JPEG, PNG, GIF, and WebP images are allowed")

    # WebP needs extra check (RIFF header is shared)
    if mime_type == "image/webp" and file_bytes[8:12] != b"WEBP":
        raise HTTPException(status_code=400, detail="Invalid file format")

    ext = mime_type.split("/")[1]
    if ext == "jpeg":
        ext = "jpg"
    filename = f"{uuid.uuid4().hex}.{ext}"
    storage_path = f"{current_user.id}/{filename}"

    try:
        supabase_admin.storage.from_("forum-images").upload(
            storage_path,
            file_bytes,
            {"content-type": mime_type},
        )
    except Exception as e:
        logger.error("Image upload failed: %s", e)
        raise HTTPException(status_code=500, detail="Image upload failed")

    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    public_url = f"{supabase_url}/storage/v1/object/public/forum-images/{storage_path}"

    image = ForumImage(
        uploader_id=current_user.id,
        storage_path=storage_path,
        file_size=len(file_bytes),
        mime_type=mime_type,
    )
    db.add(image)
    db.commit()
    db.refresh(image)

    return JSONResponse({
        "image": image.to_dict(),
        "url": public_url,
    }, status_code=201)
