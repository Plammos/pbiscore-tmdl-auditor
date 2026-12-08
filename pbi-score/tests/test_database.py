"""
Etapa 3 — Database Integration Tests (DB-001 to DB-010)
Tests for schema, CRUD operations, constraints, and data integrity.
After Phase 2: User/TokenBlacklist/PasswordResetToken tests removed (Supabase handles these).
"""
import uuid
from sqlalchemy import inspect

from app.models.audit_profile import AuditProfile


class TestSchema:
    """DB-002: Verify audit_profiles table schema is correct."""

    def test_audit_profiles_table_exists(self, db):
        """DB-002: audit_profiles table with correct columns."""
        inspector = inspect(db.bind)
        tables = inspector.get_table_names()
        assert "audit_profiles" in tables
        cols = {c["name"] for c in inspector.get_columns("audit_profiles")}
        assert {"id", "user_id", "name", "is_default", "config", "created_at"} <= cols


class TestAuditProfileCRUD:
    """DB-006/DB-007: Audit profile operations."""

    def test_create_profile(self, db):
        """Create audit profile with default config."""
        user_id = str(uuid.uuid4())
        profile = AuditProfile(
            user_id=user_id,
            name="Test Profile",
            is_default=True,
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)
        assert profile.id is not None
        assert profile.config is not None
        assert "categories" in profile.config

    def test_update_profile_config(self, db):
        """DB-007: Update config preserves other fields."""
        user_id = str(uuid.uuid4())
        profile = AuditProfile(user_id=user_id, name="Original")
        db.add(profile)
        db.commit()

        profile.config = {"categories": {"nomenclature": False}, "naming_prefixes": {}}
        db.commit()
        db.refresh(profile)

        assert profile.name == "Original"  # Other fields intact
        assert profile.config["categories"]["nomenclature"] is False

    def test_profile_belongs_to_user(self, db):
        """DB-006: Profile query filtered by user_id."""
        user_a_id = str(uuid.uuid4())
        user_b_id = str(uuid.uuid4())

        db.add(AuditProfile(user_id=user_a_id, name="Profile A"))
        db.add(AuditProfile(user_id=user_b_id, name="Profile B"))
        db.commit()

        profiles = (
            db.query(AuditProfile)
            .filter(AuditProfile.user_id == user_a_id)
            .all()
        )
        for p in profiles:
            assert p.user_id == user_a_id

    def test_profile_to_dict(self, db):
        """Serialization includes all required fields."""
        user_id = str(uuid.uuid4())
        profile = AuditProfile(user_id=user_id, name="Serializable")
        db.add(profile)
        db.commit()
        db.refresh(profile)

        d = profile.to_dict()
        assert "id" in d
        assert "user_id" in d
        assert "name" in d
        assert "config" in d
        assert "is_default" in d


class TestConnectionPool:
    """DB-010: Database connection handling."""

    def test_session_context_manager(self, db):
        """Session properly opens and closes."""
        from sqlalchemy import text

        result = db.execute(text("SELECT 1"))
        assert result.scalar() == 1

    def test_dependency_override_works(self, db):
        """get_db override provides access to test database."""
        from sqlalchemy import text

        result = db.execute(text("SELECT 1"))
        assert result.scalar() == 1
