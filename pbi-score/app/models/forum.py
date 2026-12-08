"""Forum SQLAlchemy models — posts, comments, votes, tags, images."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


class ForumPost(Base):
    __tablename__ = "forum_posts"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    author_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    category: Mapped[str] = mapped_column(String, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="open")
    has_accepted_answer: Mapped[bool] = mapped_column(Boolean, default=False)
    vote_score: Mapped[int] = mapped_column(Integer, default=0)
    comment_count: Mapped[int] = mapped_column(Integer, default=0)
    view_count: Mapped[int] = mapped_column(Integer, default=0)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow,
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow,
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "author_id": self.author_id,
            "category": self.category,
            "title": self.title,
            "slug": self.slug,
            "body": self.body,
            "status": self.status,
            "has_accepted_answer": self.has_accepted_answer,
            "vote_score": self.vote_score,
            "comment_count": self.comment_count,
            "view_count": self.view_count,
            "pinned": self.pinned,
            "locked": self.locked,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "last_activity_at": self.last_activity_at.isoformat() if self.last_activity_at else None,
        }


class ForumTag(Base):
    __tablename__ = "forum_tags"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    slug: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    usage_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "usage_count": self.usage_count,
        }


class ForumPostTag(Base):
    __tablename__ = "forum_post_tags"

    post_id: Mapped[str] = mapped_column(
        String, ForeignKey("forum_posts.id", ondelete="CASCADE"), primary_key=True,
    )
    tag_id: Mapped[str] = mapped_column(
        String, ForeignKey("forum_tags.id", ondelete="CASCADE"), primary_key=True,
    )


class ForumComment(Base):
    __tablename__ = "forum_comments"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    post_id: Mapped[str] = mapped_column(
        String, ForeignKey("forum_posts.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    author_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    parent_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("forum_comments.id", ondelete="CASCADE"), nullable=True,
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_accepted: Mapped[bool] = mapped_column(Boolean, default=False)
    vote_score: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow,
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "post_id": self.post_id,
            "author_id": self.author_id,
            "parent_id": self.parent_id,
            "body": self.body,
            "is_accepted": self.is_accepted,
            "vote_score": self.vote_score,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ForumVote(Base):
    __tablename__ = "forum_votes"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    post_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("forum_posts.id", ondelete="CASCADE"), nullable=True,
    )
    comment_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("forum_comments.id", ondelete="CASCADE"), nullable=True,
    )
    value: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ForumImage(Base):
    __tablename__ = "forum_images"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    uploader_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    post_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("forum_posts.id", ondelete="SET NULL"), nullable=True,
    )
    storage_path: Mapped[str] = mapped_column(String, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "post_id": self.post_id,
            "storage_path": self.storage_path,
            "file_size": self.file_size,
            "mime_type": self.mime_type,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
