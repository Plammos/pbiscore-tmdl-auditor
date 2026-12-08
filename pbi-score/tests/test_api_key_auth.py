import pytest
from fastapi import HTTPException
from unittest.mock import MagicMock, patch
from app.auth.api_key_auth import require_api_key
from app.auth.dependencies import AuthUser
from app.models.api_key import ApiKey
from app.core.api_keys import generate_api_key, hash_api_key


class TestRequireApiKey:
    def test_missing_header_returns_401(self, db):
        """Request without Authorization header → 401."""
        request = MagicMock()
        request.headers = {}

        with pytest.raises(HTTPException) as exc_info:
            require_api_key(request, db)
        assert exc_info.value.status_code == 401

    def test_invalid_prefix_returns_401(self, db):
        """Authorization header without 'Bearer ' prefix → 401."""
        request = MagicMock()
        request.headers = {"authorization": "Token sk_live_xxx"}

        with pytest.raises(HTTPException) as exc_info:
            require_api_key(request, db)
        assert exc_info.value.status_code == 401

    def test_unknown_key_returns_401(self, db):
        """Valid format but key not in database → 401."""
        request = MagicMock()
        request.headers = {"authorization": "Bearer sk_live_unknown_key_1234567890123456"}

        with pytest.raises(HTTPException) as exc_info:
            require_api_key(request, db)
        assert exc_info.value.status_code == 401

    def test_revoked_key_returns_401(self, db):
        """Revoked key → 401."""
        raw_key, prefix = generate_api_key()
        key = ApiKey(
            user_id="user-123",
            key_hash=hash_api_key(raw_key),
            key_prefix=prefix,
            name="Revoked Key",
            is_active=False,
        )
        db.add(key)
        db.commit()

        request = MagicMock()
        request.headers = {"authorization": f"Bearer {raw_key}"}

        with pytest.raises(HTTPException) as exc_info:
            require_api_key(request, db)
        assert exc_info.value.status_code == 401

    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="pro")
    def test_valid_key_returns_auth_user(self, mock_plan, db):
        """Valid active key → returns AuthUser with correct plan."""
        raw_key, prefix = generate_api_key()
        key = ApiKey(
            user_id="user-123",
            key_hash=hash_api_key(raw_key),
            key_prefix=prefix,
            name="Valid Key",
        )
        db.add(key)
        db.commit()

        request = MagicMock()
        request.headers = {"authorization": f"Bearer {raw_key}"}

        user = require_api_key(request, db)
        assert isinstance(user, AuthUser)
        assert user.id == "user-123"
        assert user.plan == "pro"

    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="starter")
    def test_starter_plan_returns_403(self, mock_plan, db):
        """Starter plan user → 403 Forbidden (API not available)."""
        raw_key, prefix = generate_api_key()
        key = ApiKey(
            user_id="user-starter",
            key_hash=hash_api_key(raw_key),
            key_prefix=prefix,
            name="Starter Key",
        )
        db.add(key)
        db.commit()

        request = MagicMock()
        request.headers = {"authorization": f"Bearer {raw_key}"}

        with pytest.raises(HTTPException) as exc_info:
            require_api_key(request, db)
        assert exc_info.value.status_code == 403

    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="pro")
    def test_valid_key_updates_last_used(self, mock_plan, db):
        """Successful auth updates last_used_at and usage_count."""
        raw_key, prefix = generate_api_key()
        key = ApiKey(
            user_id="user-123",
            key_hash=hash_api_key(raw_key),
            key_prefix=prefix,
            name="Track Usage",
        )
        db.add(key)
        db.commit()

        request = MagicMock()
        request.headers = {"authorization": f"Bearer {raw_key}"}

        require_api_key(request, db)

        db.refresh(key)
        assert key.last_used_at is not None
        assert key.usage_count == 1
