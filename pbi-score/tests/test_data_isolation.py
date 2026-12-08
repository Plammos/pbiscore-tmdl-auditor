"""
Etapa 7.2 — Row Level Security / IDOR Tests (S-006 to S-009)
Ensures users cannot access each other's data.
"""
import json


class TestProfileIsolation:
    """S-007: User A cannot access User B's audit profiles."""

    def test_user_b_cannot_list_user_a_profiles(self, auth_client, auth_client_b, test_user):
        """User B's profile list does not include User A's profiles."""
        # User A creates a profile
        auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "A's Profile"}),
            headers={"content-type": "application/json"},
        )

        # User B lists profiles — should be empty
        response = auth_client_b.get("/api/settings/profiles")
        assert response.status_code == 200
        profiles = response.json()
        for p in profiles:
            assert p["user_id"] != test_user.id

    def test_user_b_cannot_get_user_a_profile(self, auth_client, auth_client_b):
        """S-007: Direct access to User A's profile_id by User B → 404."""
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Private Profile"}),
            headers={"content-type": "application/json"},
        )
        profile_id = resp.json()["id"]

        response = auth_client_b.get(f"/api/settings/profiles/{profile_id}")
        assert response.status_code == 404

    def test_user_b_cannot_update_user_a_profile(self, auth_client, auth_client_b):
        """S-007: User B cannot update User A's profile."""
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Untouchable"}),
            headers={"content-type": "application/json"},
        )
        profile_id = resp.json()["id"]

        response = auth_client_b.put(
            f"/api/settings/profiles/{profile_id}",
            content=json.dumps({"name": "Hacked!"}),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 404

    def test_user_b_cannot_delete_user_a_profile(self, auth_client, auth_client_b):
        """S-007: User B cannot delete User A's profile."""
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Protected"}),
            headers={"content-type": "application/json"},
        )
        profile_id = resp.json()["id"]

        response = auth_client_b.delete(f"/api/settings/profiles/{profile_id}")
        assert response.status_code == 404

    def test_user_b_cannot_set_user_a_profile_default(self, auth_client, auth_client_b):
        """S-007: User B cannot set User A's profile as default."""
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "My Default"}),
            headers={"content-type": "application/json"},
        )
        profile_id = resp.json()["id"]

        response = auth_client_b.post(f"/api/settings/profiles/{profile_id}/default")
        assert response.status_code == 404

    def test_user_b_cannot_reset_user_a_profile(self, auth_client, auth_client_b):
        """User B cannot reset User A's profile."""
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Custom Config"}),
            headers={"content-type": "application/json"},
        )
        profile_id = resp.json()["id"]

        response = auth_client_b.post(f"/api/settings/profiles/{profile_id}/reset")
        assert response.status_code == 404

    def test_user_b_cannot_export_user_a_profile(self, auth_client, auth_client_b):
        """User B cannot export User A's profile."""
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Secret Config"}),
            headers={"content-type": "application/json"},
        )
        profile_id = resp.json()["id"]

        response = auth_client_b.get(f"/api/settings/profiles/{profile_id}/export")
        assert response.status_code == 404


class TestQueryFiltering:
    """S-006: Ensure all queries filter by user_id."""

    def test_profiles_query_always_filters_by_user(
        self, auth_client_pro, auth_client_b, test_user_pro, test_user_b
    ):
        """Both users create profiles; each only sees their own.
        Uses pro client for User A so they can create 2 profiles.
        """
        # User A (pro) creates 2 profiles
        auth_client_pro.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "A-1"}),
            headers={"content-type": "application/json"},
        )
        auth_client_pro.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "A-2"}),
            headers={"content-type": "application/json"},
        )

        # User B creates 1 profile
        auth_client_b.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "B-1"}),
            headers={"content-type": "application/json"},
        )

        # User A should see exactly 2 profiles
        resp_a = auth_client_pro.get("/api/settings/profiles")
        assert len(resp_a.json()) == 2
        for p in resp_a.json():
            assert p["user_id"] == test_user_pro.id

        # User B should see exactly 1 profile
        resp_b = auth_client_b.get("/api/settings/profiles")
        assert len(resp_b.json()) == 1
        for p in resp_b.json():
            assert p["user_id"] == test_user_b.id


class TestDefaultProfileProtection:
    """Bug fix: default profile cannot be deleted."""

    def test_cannot_delete_default_profile(self, auth_client):
        """Default profile deletion must return 400."""
        # Create first profile (auto-becomes default)
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Default"}),
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 201
        default_id = resp.json()["id"]
        assert resp.json()["is_default"] is True

        # Create second profile
        auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Other"}),
            headers={"content-type": "application/json"},
        )

        # Try to delete the default — should fail
        response = auth_client.delete(f"/api/settings/profiles/{default_id}")
        assert response.status_code == 400
        assert "default" in response.json()["detail"].lower()

    def test_cannot_delete_only_profile(self, auth_client):
        """Last remaining profile deletion must return 400."""
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Only One"}),
            headers={"content-type": "application/json"},
        )
        profile_id = resp.json()["id"]

        response = auth_client.delete(f"/api/settings/profiles/{profile_id}")
        assert response.status_code == 400

    def test_can_delete_non_default_profile(self, auth_client_pro):
        """Non-default profile can be deleted normally (pro user has higher limit)."""
        # Create default
        auth_client_pro.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Default"}),
            headers={"content-type": "application/json"},
        )

        # Create second (non-default)
        resp = auth_client_pro.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Secondary"}),
            headers={"content-type": "application/json"},
        )
        secondary_id = resp.json()["id"]
        assert resp.json()["is_default"] is False

        # Delete non-default — should succeed
        response = auth_client_pro.delete(f"/api/settings/profiles/{secondary_id}")
        assert response.status_code == 200


class TestProfileLimits:
    """Business rule: profile limits depend on plan."""

    def test_free_user_max_1_profile(self, auth_client):
        """Free user can create up to 1 profile."""
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Profile 1"}),
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 201

        # 2nd should fail
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Profile 2"}),
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 400
        assert "Maximum" in resp.json()["detail"]

    def test_pro_user_max_10_profiles(self, auth_client_pro):
        """Pro user can create up to 10 profiles."""
        from app.api.settings import limiter as settings_limiter
        for i in range(10):
            resp = auth_client_pro.post(
                "/api/settings/profiles",
                content=json.dumps({"name": f"Profile {i+1}"}),
                headers={"content-type": "application/json"},
            )
            assert resp.status_code == 201
            if i == 8:
                settings_limiter.reset()

        # 11th should fail
        resp = auth_client_pro.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Profile 11"}),
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 400
        assert "Maximum" in resp.json()["detail"]
