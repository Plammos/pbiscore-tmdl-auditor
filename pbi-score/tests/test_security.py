"""
Etapa 7 — Security Audit Tests (S-001 to S-025)
Static analysis and runtime checks for common SaaS vulnerabilities.
After Phase 2: CSRF tests removed (Supabase Auth + SameSite cookies).
"""
import logging
import re
from pathlib import Path


# Root of the pbi-score package
APP_ROOT = Path(__file__).resolve().parent.parent / "app"
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


# ═══════════════════════════════════════════════════════════════════════
# 7.1 — Environment Variables & Secrets (S-001 to S-005)
# ═══════════════════════════════════════════════════════════════════════

class TestSecretsProtection:
    """S-001 to S-005: No secrets leaking in code or config."""

    def test_env_in_gitignore(self):
        """S-002: .env is listed in .gitignore."""
        gitignore = (APP_ROOT.parent / ".gitignore").read_text()
        assert ".env" in gitignore

    def test_no_hardcoded_secrets_in_code(self):
        """S-003: No API keys, passwords, or tokens hardcoded in Python files."""
        dangerous_patterns = [
            r'(?:SECRET_KEY|API_KEY|PASSWORD|TOKEN)\s*=\s*["\'][^<"\'\n]{8,}["\']',
        ]
        for py_file in APP_ROOT.rglob("*.py"):
            content = py_file.read_text(errors="ignore")
            for pattern in dangerous_patterns:
                matches = re.findall(pattern, content)
                for match in matches:
                    # Allow os.environ[] pattern and test files
                    if "os.environ" not in content.split(match)[0].split("\n")[-1]:
                        assert False, f"Potential hardcoded secret in {py_file}: {match}"

    def test_templates_dont_expose_secrets(self):
        """S-004: Templates do not render SECRET_KEY or service keys."""
        templates_dir = APP_ROOT.parent / "templates"
        if templates_dir.exists():
            for template in templates_dir.rglob("*.html"):
                content = template.read_text(errors="ignore")
                assert "SECRET_KEY" not in content, f"SECRET_KEY exposed in {template}"
                assert "SERVICE_KEY" not in content, f"SERVICE_KEY exposed in {template}"

    def test_env_example_no_real_values(self):
        """S-005: .env.example contains only placeholders, not real secrets."""
        env_example = PROJECT_ROOT / ".env.example"
        if env_example.exists():
            content = env_example.read_text()
            for line in content.splitlines():
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    key, _, value = line.partition("=")
                    value = value.strip()
                    if key.strip() in ("AZURE_DEVOPS_PAT",):
                        assert "<" in value or "your-" in value.lower() or value == "", (
                            f"Possible real secret in .env.example: {key}={value}"
                        )


# ═══════════════════════════════════════════════════════════════════════
# 7.3 — Server-Side Validation (S-010 to S-015)
# ═══════════════════════════════════════════════════════════════════════

class TestXSSPrevention:
    """XSS prevention checks."""

    def test_login_message_param_is_escaped(self, client):
        """XSS via query param should not render raw HTML in login template."""
        xss_payload = '<script>alert("xss")</script>'
        resp = client.get(f"/auth/login?message={xss_payload}")
        assert xss_payload not in resp.text

    def test_login_arbitrary_message_not_rendered(self, client):
        """Arbitrary messages should not be rendered — only whitelisted keys."""
        resp = client.get("/auth/login?message=You+have+been+hacked!")
        assert "You have been hacked!" not in resp.text

    def test_login_safe_message_key_renders(self, client):
        """Known message keys should render their safe text."""
        resp = client.get("/auth/login?message=password_reset")
        assert resp.status_code == 200
        assert "Password reset" in resp.text or "sign in" in resp.text.lower()


class TestLogSanitization:
    """Sensitive data should not appear in log messages."""

    def test_login_failure_does_not_log_email(self, client, caplog):
        """Ensure email addresses are not logged on auth failures."""
        with caplog.at_level(logging.WARNING):
            client.post("/auth/login", data={"email": "secret@test.com", "password": "wrong"})
        assert "secret@test.com" not in caplog.text

    def test_mask_email_helper(self):
        """_mask_email should properly mask email addresses."""
        from app.auth.router import _mask_email
        assert "secret" not in _mask_email("secret@example.com")
        assert "@" in _mask_email("secret@example.com")
        assert _mask_email("") == "***"
        assert _mask_email("invalid") == "***"


class TestCORSConfiguration:
    """CORS should restrict allowed methods."""

    def test_cors_allows_delete_method(self, client):
        """CORS should allow DELETE method (needed for API key revocation)."""
        resp = client.options("/api/audit", headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "DELETE",
        })
        allowed = resp.headers.get("Access-Control-Allow-Methods", "")
        assert "DELETE" in allowed


class TestCSRFProtection:
    """CSRF protection on audit endpoints."""

    def test_audit_endpoint_requires_csrf(self, test_user, client):
        """POST /api/audit without CSRF token should return 403."""
        client.cookies.set("test_user_id", test_user.id)
        files = [("files", ("test.tmdl", b"model Test", "application/octet-stream"))]
        resp = client.post("/api/audit", files=files)
        assert resp.status_code == 403

    def test_audit_report_endpoint_requires_csrf(self, test_user, client):
        """POST /api/audit/report without CSRF token should return 403."""
        client.cookies.set("test_user_id", test_user.id)
        files = [("files", ("test.tmdl", b"model Test", "application/octet-stream"))]
        resp = client.post("/api/audit/report", files=files)
        assert resp.status_code == 403

    def test_audit_with_valid_csrf_does_not_403(self, auth_client):
        """POST /api/audit with matching CSRF tokens should not return 403."""
        files = [("files", ("test.tmdl", b"model Test", "application/octet-stream"))]
        resp = auth_client.post("/api/audit", files=files)
        # Should NOT be 403 — may be 400 (invalid files) but not CSRF rejection
        assert resp.status_code != 403


class TestCSRFCookieSecurity:
    """Verify CSRF cookie flags are properly set."""

    def test_csrf_cookie_samesite_lax(self, auth_client):
        """CSRF cookie must have SameSite=Lax."""
        response = auth_client.get("/audit")
        csrf_cookie = None
        for header_name, header_value in response.headers.multi_items():
            if header_name.lower() == "set-cookie" and "csrf_token" in header_value:
                csrf_cookie = header_value
                break
        assert csrf_cookie is not None, "CSRF cookie not set"
        assert "samesite=lax" in csrf_cookie.lower()


class TestServerSideValidation:
    """S-010 to S-015: Input validation happens on the server."""

    def test_password_validated_server_side(self, client):
        """S-011: Short password → rejected at server level."""
        from conftest import _TEST_CSRF_TOKEN
        response = client.post(
            "/auth/register",
            data={
                "email": "server@example.com",
                "password": "abc",
                "confirm_password": "abc",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400

    def test_blocked_extensions_enforced_server(self, auth_client):
        """S-013: Dangerous file extensions blocked on the server."""
        from app.core.file_handler import BLOCKED_EXTENSIONS

        for ext in list(BLOCKED_EXTENSIONS)[:5]:
            files = [("files", (f"file{ext}", b"data", "application/octet-stream"))]
            response = auth_client.post("/api/audit", files=files)
            assert response.status_code == 400, f"{ext} should be blocked"

    def test_upload_only_tmdl_extensions(self, auth_client):
        """S-013b: Only .tmdl/.tmd/.json extensions accepted."""
        files = [("files", ("script.py", b"import os", "text/plain"))]
        response = auth_client.post("/api/audit", files=files)
        assert response.status_code == 400

    def test_xss_in_model_name_neutralized(self, auth_client, tmdl_files):
        """S-014: XSS payload in model_name is not executed in response."""
        xss_payload = "<script>alert('xss')</script>"
        response = auth_client.post(
            "/api/audit",
            files=tmdl_files,
            data={"model_name": xss_payload},
        )
        if response.status_code == 200:
            data = response.json()
            report_name = data.get("report_name", "")
            # The report_name must NOT contain unescaped HTML
            assert "<script>" not in report_name, \
                f"XSS payload reflected unescaped in report_name: {report_name}"

    def test_path_traversal_in_upload(self, auth_client):
        """S-014c: Path traversal in filename is sanitized."""
        files = [("files", ("../../etc/passwd", b"root:x:0:0", "application/octet-stream"))]
        response = auth_client.post("/api/audit", files=files)
        assert response.status_code in (400, 422, 500)


# ═══════════════════════════════════════════════════════════════════════
# 7.5 — Auth Middleware Security (S-020 to S-025)
# ═══════════════════════════════════════════════════════════════════════

class TestAuthMiddlewareSecurity:
    """S-020 to S-025: Cookie and auth security."""

    def test_all_api_routes_require_auth(self, client):
        """S-020: All /api/* routes require authentication."""
        api_routes = [
            ("GET", "/api/settings/profiles"),
            ("GET", "/api/settings/defaults"),
            ("POST", "/api/settings/profiles"),
            ("POST", "/api/audit"),
            ("POST", "/api/audit/report"),
            ("POST", "/api/checkout-session"),
            ("POST", "/api/customer-portal"),
            ("GET", "/api/usage"),
        ]
        for method, path in api_routes:
            response = getattr(client, method.lower())(path, follow_redirects=False)
            assert response.status_code in (307, 401, 403, 422), (
                f"{method} {path} should require auth, got {response.status_code}"
            )

    def test_webhook_does_not_require_auth(self, client):
        """S-020b: Webhook endpoint does NOT require auth (uses signature verification)."""
        from unittest.mock import patch
        with patch("app.api.webhooks.stripe_configured", True):
            response = client.post(
                "/api/webhooks/stripe",
                content=b'{}',
                headers={"content-type": "application/json"},
                follow_redirects=False,
            )
            # Should get 400 (missing signature), NOT 307 (auth redirect)
            assert response.status_code == 400


class TestSecurityHeaders:
    """H-005: Security headers present in all responses."""

    def test_x_content_type_options(self, client):
        response = client.get("/")
        assert response.headers.get("x-content-type-options") == "nosniff"

    def test_x_frame_options(self, client):
        response = client.get("/")
        assert response.headers.get("x-frame-options") == "DENY"

    def test_referrer_policy(self, client):
        response = client.get("/")
        assert "strict-origin" in response.headers.get("referrer-policy", "")

    def test_permissions_policy(self, client):
        response = client.get("/")
        policy = response.headers.get("permissions-policy", "")
        assert "camera=()" in policy
        assert "microphone=()" in policy
        assert "geolocation=()" in policy


class TestIDORProtection:
    """Verify cross-user resource access is blocked."""

    def test_cannot_use_other_users_profile_via_api(self, auth_client, test_user, db):
        """API key user cannot load another user's audit profile."""
        from app.models.audit_profile import AuditProfile
        other_profile = AuditProfile(
            user_id="other-user-id",
            name="Other Profile",
            config={"categories": {"naming": True}},
        )
        db.add(other_profile)
        db.commit()

        # Verify the profile belongs to a different user
        assert other_profile.user_id != test_user.id

        # Try to list profiles — should NOT include other user's profile
        resp = auth_client.get("/api/settings/profiles")
        assert resp.status_code == 200
        profiles = resp.json()
        profile_ids = [p["id"] for p in profiles]
        assert other_profile.id not in profile_ids


class TestInputSanitization:
    """Verify malicious input is safely handled."""

    def test_sql_injection_in_key_id_revoke(self, auth_client_pro):
        """SQL injection payload in key_id path param returns 404, not error."""
        resp = auth_client_pro.delete("/api/v1/keys/'; DROP TABLE api_keys; --")
        assert resp.status_code == 404

    def test_sql_injection_in_key_id_special_chars(self, auth_client_pro):
        resp = auth_client_pro.delete("/api/v1/keys/1 OR 1=1")
        assert resp.status_code == 404


class TestCSRFMismatchRejection:
    """Verify mismatched CSRF tokens are rejected."""

    def test_mismatched_csrf_tokens_rejected(self, test_user, client):
        """Mismatched cookie vs header CSRF tokens must be rejected."""
        from app.core.csrf import generate_csrf_token
        token_a = generate_csrf_token()
        token_b = generate_csrf_token()
        client.cookies.set("test_user_id", test_user.id)
        client.cookies.set("csrf_token", token_a)
        resp = client.post(
            "/api/v1/keys",
            json={"name": "Test"},
            headers={"X-CSRF-Token": token_b},
        )
        assert resp.status_code == 403


class TestFileUploadSecurity:
    """File upload security checks."""

    def test_directory_traversal_prevented(self):
        """UploadSession sanitizes directory traversal attempts."""
        from app.core.file_handler import UploadSession

        with UploadSession() as session:
            try:
                session.write_file("../../../etc/passwd", b"hacked")
                written = session.temp_dir / "etc" / "passwd"
                assert written.resolve().is_relative_to(session.temp_dir.resolve())
            except ValueError:
                pass  # Expected — traversal blocked

    def test_blocked_extensions_comprehensive(self):
        """Key dangerous extensions are in the BLOCKED list."""
        from app.core.file_handler import BLOCKED_EXTENSIONS

        must_block = {".pbix", ".xlsx", ".csv", ".zip", ".7z", ".rar"}
        for ext in must_block:
            assert ext in BLOCKED_EXTENSIONS, f"{ext} should be blocked"

        assert len(BLOCKED_EXTENSIONS) >= 6

    def test_allowed_extensions_minimal(self):
        """Only TMDL-related extensions are allowed."""
        from app.core.file_handler import ALLOWED_EXTENSIONS

        assert ALLOWED_EXTENSIONS == {".tmdl", ".tmd", ".json"}
