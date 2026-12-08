from app.models.api_key import ApiKey


class TestApiKeyModel:
    def test_create_api_key(self, db):
        """ApiKey can be created with required fields."""
        key = ApiKey(
            user_id="user-123",
            key_hash="hashed_value",
            key_prefix="sk_live_abc1",
            name="Pipeline Vendas",
        )
        db.add(key)
        db.commit()
        db.refresh(key)

        assert key.id is not None
        assert key.user_id == "user-123"
        assert key.key_hash == "hashed_value"
        assert key.key_prefix == "sk_live_abc1"
        assert key.name == "Pipeline Vendas"
        assert key.is_active is True
        assert key.last_used_at is None
        assert key.usage_count == 0
        assert key.created_at is not None
        assert key.revoked_at is None

    def test_to_dict_excludes_hash(self, db):
        """to_dict() must NEVER expose key_hash."""
        key = ApiKey(
            user_id="user-123",
            key_hash="secret_hash",
            key_prefix="sk_live_abc1",
            name="Test Key",
        )
        db.add(key)
        db.commit()
        db.refresh(key)

        d = key.to_dict()
        assert "key_hash" not in d
        assert d["key_prefix"] == "sk_live_abc1"
        assert d["name"] == "Test Key"
        assert d["is_active"] is True

    def test_multiple_keys_per_user(self, db):
        """A user can have multiple API keys."""
        for i in range(3):
            db.add(ApiKey(
                user_id="user-123",
                key_hash=f"hash_{i}",
                key_prefix=f"sk_live_{i:04d}",
                name=f"Key {i}",
            ))
        db.commit()

        keys = db.query(ApiKey).filter(ApiKey.user_id == "user-123").all()
        assert len(keys) == 3
