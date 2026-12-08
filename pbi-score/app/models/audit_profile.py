"""AuditProfile SQLAlchemy model — stores user audit configuration profiles."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# ── System defaults (single source of truth) ──
DEFAULT_CATEGORIES = {
    "nomenclature": True,
    "dax": True,
    "relationships": True,
    "governance": True,
}

DEFAULT_NAMING_PREFIXES = {
    "cd_": "cd_",
    "nm_": "nm_",
    "ds_": "ds_",
    "id_": "id_",
    "dt_": "dt_",
    "hr_": "hr_",
    "ts_": "ts_",
    "fl_": "fl_",
    "qt_": "qt_",
    "qtd_": "qtd_",
    "nu_": "nu_",
    "nr_": "nr_",
    "vl_": "vl_",
    "pc_": "pc_",
    "c_": "c_",
    "cg_": "cg_",
}


def _default_config() -> dict:
    return {
        "categories": dict(DEFAULT_CATEGORIES),
        "naming_prefixes": dict(DEFAULT_NAMING_PREFIXES),
    }


class AuditProfile(Base):
    __tablename__ = "audit_profiles"

    id: Mapped[str] = mapped_column(
        String, primary_key=True, default=lambda: str(uuid.uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        String, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    config: Mapped[dict] = mapped_column(
        JSON, default=_default_config
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "user_id": str(self.user_id),
            "name": self.name,
            "is_default": self.is_default,
            "config": self.config,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
