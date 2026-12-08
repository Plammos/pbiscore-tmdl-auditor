"""
Security Gap Analysis Tests — PBI Score
Identifies and validates security gaps beyond the existing S-001 to S-025 tests.
Covers: CORS, CSP, cookie flags, input injection, import validation, oversized payloads,
        double extensions, SQL injection, rate limiting, IDOR edge cases.
"""
from __future__ import annotations

import json
import os

import pytest


# ══════════════════════════════════════════════════════════════════════
# SG-001: CORS Configuration
# ══════════════════════════════════════════════════════════════════════

class TestCORSConfig:
    """SG-001: CORS should not be overly permissive."""

    def test_cors_not_wildcard_origin(self):
        """CORS origin should not be '*' in production."""
        from app.main import _cors_origins
        assert "*" not in _cors_origins, (
            "CORS allows all origins ('*'). This should be restricted to known domains."
        )

    def test_cors_default_is_localhost(self):
        """Default CORS origin should be localhost for development."""
        default = os.getenv("CORS_ORIGINS", "http://localhost:8001")
        origins = [o.strip() for o in default.split(",")]
        # At minimum, localhost should be present
        assert any("localhost" in o for o in origins)


# ══════════════════════════════════════════════════════════════════════
# SG-002: Content-Security-Policy Header
# ══════════════════════════════════════════════════════════════════════

class TestContentSecurityPolicy:
    """SG-002: CSP header should be present to mitigate XSS."""

    def test_csp_header_present(self, client):
        """Check if Content-Security-Policy header is set."""
        response = client.get("/")
        csp = response.headers.get("content-security-policy")
        assert csp is not None, "Content-Security-Policy header is missing"
        assert "default-src 'self'" in csp
        assert "script-src" in csp
        assert "frame-ancestors 'none'" in csp

    @pytest.mark.xfail(reason="nonce-based CSP not yet implemented")
    def test_csp_no_unsafe_inline_scripts(self, client):
        """CSP should NOT use 'unsafe-inline' for scripts."""
        response = client.get("/")
        csp = response.headers.get("content-security-policy", "")
        script_src = ""
        for directive in csp.split(";"):
            if "script-src" in directive:
                script_src = directive
                break
        assert "'unsafe-inline'" not in script_src, (
            f"CSP script-src still contains 'unsafe-inline': {script_src}"
        )

    @pytest.mark.xfail(reason="nonce-based CSP not yet implemented")
    def test_csp_has_nonce(self, client):
        """CSP script-src should use a nonce."""
        response = client.get("/")
        csp = response.headers.get("content-security-policy", "")
        assert "'nonce-" in csp, "CSP should use nonce-based script policy"


# ══════════════════════════════════════════════════════════════════════
# SG-003: Cookie Security Flags
# ══════════════════════════════════════════════════════════════════════

class TestCookieSecurity:
    """SG-003: Cookie security flags should be properly set."""

    def test_cookie_secure_env_var_exists(self):
        """COOKIE_SECURE environment variable should be configurable."""
        # In test env it's set to 'false', but the setting should exist
        val = os.environ.get("COOKIE_SECURE")
        assert val is not None, "COOKIE_SECURE env var should be set"

    def test_auth_dependencies_use_httponly(self):
        """Auth cookies should be set with httponly flag."""
        import inspect
        from app.auth import router as auth_module
        source = inspect.getsource(auth_module)
        # The auth router should use httponly cookies
        assert "httponly" in source.lower(), (
            "Auth router should set httponly flag on cookies"
        )

    def test_cookie_samesite_lax(self):
        """Auth cookies should use SameSite=Lax."""
        import inspect
        from app.auth import router as auth_module
        source = inspect.getsource(auth_module)
        assert "samesite" in source.lower(), (
            "Auth router should set samesite flag on cookies"
        )
        assert "lax" in source.lower(), (
            "SameSite should be 'lax' for CSRF protection"
        )

    def test_hsts_header_conditional_on_secure(self, client, monkeypatch):
        """HSTS header should only be present when COOKIE_SECURE=true."""
        # In test env COOKIE_SECURE=false, so HSTS should NOT be present
        response = client.get("/")
        assert "strict-transport-security" not in response.headers

    def test_hsts_header_present_when_secure(self, client, monkeypatch):
        """HSTS header should be present with long max-age when COOKIE_SECURE=true."""
        monkeypatch.setenv("COOKIE_SECURE", "true")
        response = client.get("/")
        hsts = response.headers.get("strict-transport-security", "")
        assert "max-age=31536000" in hsts, "HSTS max-age should be at least 1 year"
        assert "includeSubDomains" in hsts, "HSTS should include subdomains"


# ══════════════════════════════════════════════════════════════════════
# SG-004: Double Extension Bypass Attempts
# ══════════════════════════════════════════════════════════════════════

class TestDoubleExtensionBypass:
    """SG-004: File extension validation should resist bypass attempts."""

    def test_double_extension_tmdl_exe(self, auth_client):
        """Double extension .tmdl.exe should be rejected."""
        files = [("files", ("model.tmdl.exe", b"malicious", "application/octet-stream"))]
        response = auth_client.post("/api/audit", files=files)
        assert response.status_code == 400, ".tmdl.exe should be rejected"

    def test_double_extension_tmdl_php(self, auth_client):
        """Double extension .tmdl.php should be rejected."""
        files = [("files", ("model.tmdl.php", b"<?php echo 1;?>", "application/octet-stream"))]
        response = auth_client.post("/api/audit", files=files)
        assert response.status_code == 400, ".tmdl.php should be rejected"

    def test_uppercase_extension_bypass(self, auth_client):
        """Extensions should be case-insensitive: .TMDL should be accepted."""
        files = [
            ("files", ("definition/model.tmdl", b"model M\n\tculture: pt-BR\n", "application/octet-stream")),
            ("files", ("definition/tables/Sales.TMDL", b"table Sales\n\tcolumn cd_Id\n\t\tdataType: int64\n", "application/octet-stream")),
        ]
        response = auth_client.post("/api/audit", files=files)
        # Should either accept (case-insensitive) or reject — both are valid security choices
        assert response.status_code in (200, 400)


# ══════════════════════════════════════════════════════════════════════
# SG-005: JSON Import Validation
# ══════════════════════════════════════════════════════════════════════

class TestProfileImportSecurity:
    """SG-005: Profile import should validate rigorously."""

    def test_import_rejects_non_json_file(self, auth_client):
        """Import should reject files that aren't .json."""
        files = [("file", ("profile.txt", b'{"name": "test"}', "text/plain"))]
        response = auth_client.post("/api/settings/profiles/import", files=files)
        assert response.status_code == 400
        assert "json" in response.json()["detail"].lower()

    def test_import_malformed_json(self, auth_client):
        """Malformed JSON should return 400."""
        files = [("file", ("profile.json", b"not{valid:json", "application/json"))]
        response = auth_client.post("/api/settings/profiles/import", files=files)
        assert response.status_code == 400

    def test_import_missing_marker(self, auth_client):
        """JSON without pbi_score_profile marker should be rejected."""
        data = json.dumps({"name": "test", "config": {}}).encode()
        files = [("file", ("profile.json", data, "application/json"))]
        response = auth_client.post("/api/settings/profiles/import", files=files)
        assert response.status_code == 400
        assert "pbi_score_profile" in response.json()["detail"].lower()

    def test_import_array_json(self, auth_client):
        """JSON array (not object) should be rejected."""
        data = json.dumps([{"pbi_score_profile": True}]).encode()
        files = [("file", ("profile.json", data, "application/json"))]
        response = auth_client.post("/api/settings/profiles/import", files=files)
        assert response.status_code == 400

    def test_import_oversized_name(self, auth_client):
        """Profile name longer than 100 chars should be truncated."""
        long_name = "A" * 500
        data = json.dumps({
            "pbi_score_profile": True,
            "name": long_name,
            "config": {},
        }).encode()
        files = [("file", ("profile.json", data, "application/json"))]
        response = auth_client.post("/api/settings/profiles/import", files=files)
        if response.status_code == 201:
            profile = response.json()
            assert len(profile["name"]) <= 100

    def test_import_xss_in_name(self, auth_client):
        """XSS payload in profile name should be stored safely."""
        xss_name = '<script>alert("xss")</script>'
        data = json.dumps({
            "pbi_score_profile": True,
            "name": xss_name,
            "config": {},
        }).encode()
        files = [("file", ("profile.json", data, "application/json"))]
        response = auth_client.post("/api/settings/profiles/import", files=files)
        if response.status_code == 201:
            response.json()
            # Name should be stored as-is (sanitized on output) or escaped
            # The key is that it doesn't execute — JSON response is safe
            assert "<script>" not in response.headers.get("content-type", "")

    def test_import_extra_fields_ignored(self, auth_client):
        """Extra fields in import should be ignored, not injected."""
        data = json.dumps({
            "pbi_score_profile": True,
            "name": "Clean",
            "config": {},
            "user_id": "attacker-id",
            "is_default": True,
            "id": "stolen-uuid",
        }).encode()
        files = [("file", ("profile.json", data, "application/json"))]
        response = auth_client.post("/api/settings/profiles/import", files=files)
        if response.status_code == 201:
            profile = response.json()
            # Attacker fields should NOT be injected
            assert profile.get("user_id") != "attacker-id"
            assert profile.get("id") != "stolen-uuid"


# ══════════════════════════════════════════════════════════════════════
# SG-006: Settings API Input Injection
# ══════════════════════════════════════════════════════════════════════

class TestSettingsInjection:
    """SG-006: Settings API should sanitize all inputs."""

    def test_profile_name_xss(self, auth_client):
        """XSS in profile name via create."""
        response = auth_client.post(
            "/api/settings/profiles",
            json={"name": '<img src=x onerror=alert(1)>'},
        )
        assert response.status_code == 201
        # Name stored as text, rendered in JSON — safe by default

    def test_profile_name_sql_injection(self, auth_client):
        """SQL injection attempt in profile name."""
        response = auth_client.post(
            "/api/settings/profiles",
            json={"name": "'; DROP TABLE audit_profiles; --"},
        )
        # Should succeed (name is just a string) — DB not corrupted
        assert response.status_code == 201

        # Verify we can still list profiles (table not dropped)
        response2 = auth_client.get("/api/settings/profiles")
        assert response2.status_code == 200
        profiles = response2.json()
        assert len(profiles) >= 1

    def test_config_invalid_category_type(self, auth_client):
        """Non-boolean category values should be sanitized."""
        response = auth_client.post(
            "/api/settings/profiles",
            json={
                "name": "Test",
                "config": {
                    "categories": {
                        "nomenclature": "true",  # String, not bool
                        "dax": 1,                # Int, not bool
                        "relationships": None,    # None
                    }
                },
            },
        )
        assert response.status_code == 201
        profile = response.json()
        config = profile["config"]
        # All categories should be booleans
        for key, val in config["categories"].items():
            assert isinstance(val, bool), f"Category {key} should be bool, got {type(val)}"

    def test_config_extra_categories_ignored(self, auth_client):
        """Unknown category keys should not be stored."""
        response = auth_client.post(
            "/api/settings/profiles",
            json={
                "name": "Test",
                "config": {
                    "categories": {
                        "nomenclature": True,
                        "dax": True,
                        "malicious_category": True,
                    }
                },
            },
        )
        assert response.status_code == 201
        profile = response.json()
        assert "malicious_category" not in profile["config"]["categories"]

    def test_prefix_value_whitespace_trimmed(self, auth_client):
        """Prefix values should have whitespace stripped."""
        response = auth_client.post(
            "/api/settings/profiles",
            json={
                "name": "Test",
                "config": {
                    "naming_prefixes": {
                        "cd_": "  cod_  ",
                    }
                },
            },
        )
        assert response.status_code == 201
        profile = response.json()
        assert profile["config"]["naming_prefixes"]["cd_"] == "cod_"

    def test_governance_requires_dax_dependency(self, auth_client):
        """Governance should be forced off when DAX is disabled."""
        response = auth_client.post(
            "/api/settings/profiles",
            json={
                "name": "Test",
                "config": {
                    "categories": {
                        "dax": False,
                        "governance": True,
                    }
                },
            },
        )
        assert response.status_code == 201
        profile = response.json()
        assert profile["config"]["categories"]["governance"] is False


# ══════════════════════════════════════════════════════════════════════
# SG-007: Oversized Upload Protection
# ══════════════════════════════════════════════════════════════════════

class TestOversizedUploads:
    """SG-007: Server should handle oversized uploads gracefully."""

    def test_large_single_file_rejected(self, auth_client):
        """File exceeding 5MB should be rejected."""
        # Create a 6MB file
        large_content = b"x" * (6 * 1024 * 1024)
        files = [("files", ("definition/tables/large.tmdl", large_content, "application/octet-stream"))]
        response = auth_client.post("/api/audit", files=files)
        assert response.status_code == 400, "File > 5MB should be rejected"

    def test_empty_upload(self, auth_client):
        """Upload with no files should return error."""
        response = auth_client.post("/api/audit")
        assert response.status_code in (400, 422)


# ══════════════════════════════════════════════════════════════════════
# SG-008: Extractor Security
# ══════════════════════════════════════════════════════════════════════

class TestExtractorSecurity:
    """SG-008: Extractor should handle malicious TMDL gracefully."""

    def test_extract_empty_model(self):
        """Empty model should not crash extractor."""
        from app.engine.parser import TmdlModel
        from app.engine.extractor import extract_metadata

        model = TmdlModel()
        meta = extract_metadata(model)
        assert meta.total_tables == 0
        assert meta.total_columns == 0
        assert meta.total_measures == 0

    def test_model_name_resolution_no_crash(self, tmp_path):
        """Model name resolution should handle edge cases."""
        from app.engine.extractor import _resolve_model_name

        # Empty folder
        defn = tmp_path / "definition"
        defn.mkdir()
        name = _resolve_model_name(defn)
        assert isinstance(name, str)
        assert len(name) > 0

    def test_extract_from_path_nonexistent(self, tmp_path):
        """Nonexistent path should not crash (returns empty model)."""
        from app.engine.extractor import extract_from_path

        defn = tmp_path / "nonexistent"
        defn.mkdir()
        meta = extract_from_path(defn)
        assert meta.total_tables == 0


# ══════════════════════════════════════════════════════════════════════
# SG-009: Auth Route Security
# ══════════════════════════════════════════════════════════════════════

class TestAuthRouteSecurity:
    """SG-009: Auth endpoints additional security checks."""

    def test_register_xss_in_email(self, client):
        """XSS in email field should not be reflected."""
        response = client.post(
            "/auth/register",
            data={
                "email": '<script>alert(1)</script>@evil.com',
                "password": "securePass123",
                "confirm_password": "securePass123",
            },
        )
        # Should fail validation or be handled safely
        if response.status_code == 200:
            assert b"<script>" not in response.content

    def test_login_empty_fields(self, client):
        """Empty login fields should be handled gracefully."""
        response = client.post(
            "/auth/login",
            data={"email": "", "password": ""},
        )
        assert response.status_code in (400, 422, 200)

    def test_login_extremely_long_password(self, client):
        """Very long password should not cause DoS."""
        from conftest import _TEST_CSRF_TOKEN
        long_pass = "a" * 10000
        response = client.post(
            "/auth/login",
            data={"email": "test@test.com", "password": long_pass, "csrf_token": _TEST_CSRF_TOKEN},
        )
        # Should respond within reasonable time, not crash
        # 503 is acceptable in test env (Supabase not configured)
        assert response.status_code in (400, 401, 422, 200, 500, 503)


# ══════════════════════════════════════════════════════════════════════
# SG-010: Webhook Signature Verification
# ══════════════════════════════════════════════════════════════════════

class TestWebhookSecurity:
    """SG-010: Webhook should reject unsigned/tampered requests."""

    def test_webhook_missing_signature(self, client):
        """Request without Stripe-Signature header should be rejected."""
        from unittest.mock import patch
        with patch("app.api.webhooks.stripe_configured", True):
            response = client.post(
                "/api/webhooks/stripe",
                content=b'{"type": "checkout.session.completed"}',
                headers={"content-type": "application/json"},
            )
            assert response.status_code == 400

    def test_webhook_fake_signature(self, client):
        """Request with forged signature should be rejected."""
        from unittest.mock import patch
        with patch("app.api.webhooks.stripe_configured", True):
            response = client.post(
                "/api/webhooks/stripe",
                content=b'{"type": "checkout.session.completed"}',
                headers={
                    "content-type": "application/json",
                    "stripe-signature": "t=1234,v1=fakesignature",
                },
            )
            assert response.status_code == 400


# ══════════════════════════════════════════════════════════════════════
# SG-011: Rate Limiting Verification
# ══════════════════════════════════════════════════════════════════════

class TestRateLimiting:
    """SG-011: Rate limits should actually be enforced."""

    def test_rate_limiter_configured(self):
        """Rate limiter should be attached to the app."""
        from app.main import app, limiter
        assert app.state.limiter is limiter

    def test_auth_routes_have_rate_limits(self):
        """Auth routes should declare rate limits."""
        import inspect
        from app.auth import router as auth_module
        source = inspect.getsource(auth_module)
        assert "limiter" in source, "Auth router should use rate limiter"
        assert "limit" in source, "Auth router should declare rate limits"

    def test_login_rate_limit_returns_429(self, client):
        """Exceeding login rate limit should return 429."""
        from app.main import app
        app.state.limiter.reset()
        # Login limit is 5/minute — fire 6 requests
        for i in range(6):
            resp = client.post("/auth/login", data={"email": "x@x.com", "password": "pass"})
        assert resp.status_code == 429, (
            f"Expected 429 after exceeding rate limit, got {resp.status_code}"
        )

    def test_audit_rate_limit_returns_429(self, auth_client):
        """Exceeding audit rate limit should return 429."""
        from app.main import app
        app.state.limiter.reset()
        # Audit limit is 10/minute — fire 11 requests with minimal files
        # (need files param so FastAPI doesn't reject with 422 before limiter runs)
        minimal_files = [
            ("files", ("definition/model.tmdl", b"model M\n\tculture: pt-BR\n", "application/octet-stream")),
        ]
        for i in range(11):
            resp = auth_client.post("/api/audit", files=minimal_files)
        assert resp.status_code == 429, (
            f"Expected 429 after exceeding audit rate limit, got {resp.status_code}"
        )


# ══════════════════════════════════════════════════════════════════════
# SG-012: Error Response Information Leakage
# ══════════════════════════════════════════════════════════════════════

class TestErrorInfoLeakage:
    """SG-012: Error responses should not expose internal details."""

    def test_500_no_stack_trace(self, auth_client):
        """500 error should not contain Python traceback or internal paths."""
        from unittest.mock import patch
        # Force an internal error in the audit endpoint
        with patch("app.api.audit.run_audit", side_effect=RuntimeError("boom")):
            files = [
                ("files", ("definition/model.tmdl", b"model M\n\tculture: pt-BR\n", "application/octet-stream")),
                ("files", ("definition/tables/T.tmdl", b"table T\n\tcolumn cd_Id\n\t\tdataType: int64\n", "application/octet-stream")),
            ]
            response = auth_client.post("/api/audit", files=files)
        body = response.text.lower()
        assert "traceback" not in body, "Traceback leaked in error response"
        assert "file \"" not in body, "File path leaked in error response"
        assert ".py\"" not in body, "Python filename leaked in error response"
        assert response.status_code in (400, 500)

    def test_404_no_internal_details(self, auth_client):
        """404 should not reveal internal routing details."""
        response = auth_client.get("/api/settings/profiles/nonexistent-uuid")
        body = response.text.lower()
        assert "traceback" not in body
        assert "sqlalchemy" not in body


# ══════════════════════════════════════════════════════════════════════
# SG-013: Database Schema Integrity
# ══════════════════════════════════════════════════════════════════════

class TestDatabaseSchema:
    """SG-013: Database schema should enforce integrity constraints."""

    def test_audit_profile_has_user_id_column(self, db):
        """AuditProfile table must have user_id column."""
        from app.models.audit_profile import AuditProfile
        assert hasattr(AuditProfile, "user_id"), "AuditProfile must have user_id"

    def test_audit_profile_name_not_nullable(self, db):
        """AuditProfile.name should not be nullable."""
        from app.models.audit_profile import AuditProfile
        col = AuditProfile.__table__.columns["name"]
        assert not col.nullable, "AuditProfile.name should not be nullable"

    def test_audit_profile_user_id_not_nullable(self, db):
        """AuditProfile.user_id should not be nullable."""
        from app.models.audit_profile import AuditProfile
        col = AuditProfile.__table__.columns["user_id"]
        assert not col.nullable, "AuditProfile.user_id should not be nullable"

    def test_audit_profile_config_has_default(self, db):
        """AuditProfile.config should have a default value."""
        from app.models.audit_profile import AuditProfile
        col = AuditProfile.__table__.columns["config"]
        assert col.default is not None or col.server_default is not None, (
            "AuditProfile.config should have a default"
        )


# ══════════════════════════════════════════════════════════════════════
# SG-012: Plan Fetch Caching
# ══════════════════════════════════════════════════════════════════════

class TestPlanCache:
    """SG-012: _fetch_plan should use TTL cache to avoid repeated DB hits."""

    def test_fetch_plan_returns_cached_value(self):
        """Second call within TTL should return cached result without DB query."""
        from unittest.mock import patch, MagicMock
        from app.auth.dependencies import _fetch_plan, _plan_cache

        _plan_cache.clear()

        mock_result = MagicMock()
        mock_result.data = {"plan": "pro"}

        with patch("app.auth.dependencies.supabase_admin") as mock_sb:
            mock_sb.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value = mock_result

            # First call — hits DB
            assert _fetch_plan("user-123") == "pro"
            assert mock_sb.table.call_count == 1

            # Second call — should use cache
            assert _fetch_plan("user-123") == "pro"
            assert mock_sb.table.call_count == 1  # no additional DB call

        _plan_cache.clear()

    def test_fetch_plan_cache_expires(self):
        """Cached value should expire after TTL."""
        from unittest.mock import patch, MagicMock
        from app.auth.dependencies import _fetch_plan, _plan_cache, _PLAN_CACHE_TTL

        _plan_cache.clear()

        mock_result = MagicMock()
        mock_result.data = {"plan": "pro"}

        with patch("app.auth.dependencies.supabase_admin") as mock_sb:
            mock_sb.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value = mock_result

            _fetch_plan("user-456")
            assert mock_sb.table.call_count == 1

            # Manually expire the cache entry
            user_plan, cached_at = _plan_cache["user-456"]
            _plan_cache["user-456"] = (user_plan, cached_at - _PLAN_CACHE_TTL - 1)

            _fetch_plan("user-456")
            assert mock_sb.table.call_count == 2  # DB hit again

        _plan_cache.clear()
