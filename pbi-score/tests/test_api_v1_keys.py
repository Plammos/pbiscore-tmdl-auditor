from app.models.api_key import ApiKey
from app.core.api_keys import generate_api_key, hash_api_key


class TestApiKeyManagement:
    def test_create_key_requires_auth(self, client):
        """POST /api/v1/keys without web auth → redirect."""
        resp = client.post("/api/v1/keys", json={"name": "Test"}, follow_redirects=False)
        assert resp.status_code == 307

    def test_create_key_success(self, auth_client_pro, test_user_pro):
        """Pro user can create API key."""
        resp = auth_client_pro.post("/api/v1/keys", json={"name": "Pipeline Vendas"})
        assert resp.status_code == 201
        data = resp.json()
        assert "raw_key" in data  # Shown once
        assert data["raw_key"].startswith("sk_live_")
        assert "key" in data
        assert data["key"]["name"] == "Pipeline Vendas"
        assert "key_hash" not in data["key"]

    def test_create_key_free_plan_forbidden(self, auth_client, test_user):
        """Free/Starter plan → 403."""
        resp = auth_client.post("/api/v1/keys", json={"name": "Test"})
        assert resp.status_code == 403

    def test_list_keys(self, auth_client_pro, test_user_pro, db):
        """GET /api/v1/keys returns user's keys."""
        for i in range(2):
            raw_key, prefix = generate_api_key()
            db.add(ApiKey(
                user_id=test_user_pro.id,
                key_hash=hash_api_key(raw_key),
                key_prefix=prefix,
                name=f"Key {i}",
            ))
        db.commit()

        resp = auth_client_pro.get("/api/v1/keys")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2

    def test_revoke_key(self, auth_client_pro, test_user_pro, db):
        """DELETE /api/v1/keys/{id} revokes (deactivates) the key."""
        raw_key, prefix = generate_api_key()
        key = ApiKey(
            user_id=test_user_pro.id,
            key_hash=hash_api_key(raw_key),
            key_prefix=prefix,
            name="To Revoke",
        )
        db.add(key)
        db.commit()
        key_id = key.id

        resp = auth_client_pro.delete(f"/api/v1/keys/{key_id}")
        assert resp.status_code == 200

        db.refresh(key)
        assert key.is_active is False
        assert key.revoked_at is not None

    def test_cannot_revoke_other_user_key(self, auth_client_pro, db):
        """Cannot revoke another user's key → 404."""
        raw_key, prefix = generate_api_key()
        key = ApiKey(
            user_id="other-user-999",
            key_hash=hash_api_key(raw_key),
            key_prefix=prefix,
            name="Other's Key",
        )
        db.add(key)
        db.commit()

        resp = auth_client_pro.delete(f"/api/v1/keys/{key.id}")
        assert resp.status_code == 404

    def test_create_key_exceeds_max_limit(self, auth_client_pro, test_user_pro, db):
        """Creating more than 10 active keys returns 400."""
        for i in range(10):
            raw_key, prefix = generate_api_key()
            db.add(ApiKey(
                user_id=test_user_pro.id,
                key_hash=hash_api_key(raw_key),
                key_prefix=prefix,
                name=f"Key {i}",
            ))
        db.commit()

        resp = auth_client_pro.post("/api/v1/keys", json={"name": "One Too Many"})
        assert resp.status_code == 400
        assert "Maximum" in resp.json()["detail"]
