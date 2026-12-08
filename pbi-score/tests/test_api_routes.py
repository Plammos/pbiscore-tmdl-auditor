"""
Etapa 2 — API Route Tests (F-007 to F-013)
Tests for public routes, protected routes, and the audit API.
"""


class TestPublicRoutes:
    """F-007: Routes that should be accessible without authentication."""

    def test_landing_page_returns_200(self, client):
        """F-007: GET / returns landing page with 200."""
        response = client.get("/")
        assert response.status_code == 200
        assert "PBI Score" in response.text

    def test_login_page_returns_200(self, client):
        """Login page is public."""
        response = client.get("/auth/login")
        assert response.status_code == 200

    def test_register_page_returns_200(self, client):
        """Register page is public."""
        response = client.get("/auth/register")
        assert response.status_code == 200

    def test_forgot_password_page_returns_200(self, client):
        """Forgot password page is public."""
        response = client.get("/auth/forgot-password")
        assert response.status_code == 200


class TestProtectedRoutes:
    """F-008/F-009: Routes that require auth should redirect."""

    def test_audit_page_requires_auth(self, client):
        """F-008: GET /audit without auth → redirect to login."""
        response = client.get("/audit", follow_redirects=False)
        assert response.status_code == 307
        assert "/auth/login" in response.headers.get("location", "")

    def test_settings_page_requires_auth(self, client):
        """F-009: GET /settings without auth → redirect to login."""
        response = client.get("/settings", follow_redirects=False)
        assert response.status_code == 307
        assert "/auth/login" in response.headers.get("location", "")

    def test_audit_page_accessible_with_auth(self, auth_client):
        """Authenticated user can access /audit."""
        response = auth_client.get("/audit")
        assert response.status_code == 200

    def test_settings_page_accessible_with_auth(self, auth_client):
        """Authenticated user can access /settings."""
        response = auth_client.get("/settings")
        assert response.status_code == 200

    def test_settings_profiles_requires_auth(self, client):
        """GET /api/settings/profiles without auth → redirect."""
        response = client.get("/api/settings/profiles", follow_redirects=False)
        assert response.status_code == 307

    def test_settings_defaults_requires_auth(self, client):
        """GET /api/settings/defaults without auth → redirect."""
        response = client.get("/api/settings/defaults", follow_redirects=False)
        assert response.status_code == 307


class TestProfileNameSanitization:
    """Profile names should be sanitized."""

    def test_profile_name_rejects_control_characters(self, auth_client):
        """Profile names should strip control characters."""
        resp = auth_client.post(
            "/api/settings/profiles",
            json={"name": "Test\x00Profile\x01"},
        )
        data = resp.json()
        name = data.get("name", "")
        assert "\x00" not in name
        assert "\x01" not in name
        assert "TestProfile" in name

    def test_profile_name_collapses_whitespace(self, auth_client):
        """Profile names should collapse multiple spaces."""
        resp = auth_client.post(
            "/api/settings/profiles",
            json={"name": "  Too   Many    Spaces  "},
        )
        data = resp.json()
        assert data.get("name") == "Too Many Spaces"

    def test_empty_profile_name_gets_default(self, auth_client):
        """Empty profile name should default to 'New Profile'."""
        resp = auth_client.post(
            "/api/settings/profiles",
            json={"name": ""},
        )
        data = resp.json()
        assert data.get("name") == "New Profile"


class TestAuditAPI:
    """F-010 to F-013: Audit endpoint tests."""

    def test_audit_no_files_returns_error(self, auth_client):
        """F-011: POST /api/audit without files → 400 or 422."""
        response = auth_client.post("/api/audit")
        assert response.status_code in (400, 422)

    def test_audit_blocked_extension(self, auth_client):
        """F-012: POST /api/audit with .exe file → 400."""
        files = [("files", ("malware.exe", b"MZ evil content", "application/octet-stream"))]
        response = auth_client.post("/api/audit", files=files)
        assert response.status_code == 400

    def test_audit_blocked_extension_pbix(self, auth_client):
        """Blocked extension: .pbix → 400."""
        files = [("files", ("model.pbix", b"PK data", "application/octet-stream"))]
        response = auth_client.post("/api/audit", files=files)
        assert response.status_code == 400

    def test_audit_blocked_extension_xlsx(self, auth_client):
        """Blocked extension: .xlsx → 400."""
        files = [("files", ("data.xlsx", b"PK data", "application/octet-stream"))]
        response = auth_client.post("/api/audit", files=files)
        assert response.status_code == 400

    def test_audit_unsupported_extension(self, auth_client):
        """Unsupported extension: .py → 400."""
        files = [("files", ("script.py", b"print('hack')", "text/plain"))]
        response = auth_client.post("/api/audit", files=files)
        assert response.status_code == 400

    def test_audit_requires_auth(self, client):
        """POST /api/audit without auth → redirect."""
        response = client.post("/api/audit", follow_redirects=False)
        assert response.status_code == 307

    def test_audit_report_requires_auth(self, client):
        """POST /api/audit/report without auth → redirect."""
        response = client.post("/api/audit/report", follow_redirects=False)
        assert response.status_code == 307

    def test_audit_with_valid_tmdl(self, auth_client, tmdl_files):
        """F-010: POST /api/audit with valid TMDL → 200 with JSON score."""
        response = auth_client.post("/api/audit", files=tmdl_files)
        assert response.status_code == 200
        data = response.json()
        assert "score" in data
        assert "overall" in data["score"]

    def test_audit_report_with_valid_tmdl(self, auth_client, tmdl_files):
        """F-013: POST /api/audit/report → 200 with HTML."""
        response = auth_client.post("/api/audit/report", files=tmdl_files)
        assert response.status_code == 200
        assert "text/html" in response.headers.get("content-type", "")

    def test_audit_with_model_name(self, auth_client, tmdl_files):
        """Audit with custom model_name populates report_name."""
        response = auth_client.post(
            "/api/audit",
            files=tmdl_files,
            data={"model_name": "My Model"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data.get("report_name") == "My Model"

    def test_audit_rejects_oversized_content_length(self, auth_client):
        """Content-Length exceeding MAX_UPLOAD_SIZE → 413."""
        files = [("files", ("model.tmdl", b"x", "application/octet-stream"))]
        response = auth_client.post(
            "/api/audit",
            files=files,
            headers={"content-length": "999999999"},
        )
        assert response.status_code == 413

    def test_audit_no_definition_folder(self, auth_client):
        """Upload valid extension but no definition/ structure → 400."""
        files = [("files", ("stray.tmdl", b"table Orphan\n", "application/octet-stream"))]
        response = auth_client.post("/api/audit", files=files)
        # Parser may fail or no definition folder found
        assert response.status_code in (400, 500)
