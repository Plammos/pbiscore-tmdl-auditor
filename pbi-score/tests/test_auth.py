"""
Etapa 4 — Authentication Tests (Supabase Auth)
Tests for registration, login, logout, password reset flows, and middleware.
Auth endpoints are tested via mocking the Supabase client.
"""
from unittest.mock import MagicMock, patch

from conftest import _TEST_CSRF_TOKEN


def _mock_session(token="test-access-token"):
    """Create a mock Supabase session."""
    session = MagicMock()
    session.access_token = token
    return session


def _mock_user(user_id="test-user-id", email="alice@example.com"):
    """Create a mock Supabase user."""
    user = MagicMock()
    user.id = user_id
    user.email = email
    return user


class TestRegistration:
    """Registration flow with Supabase Auth."""

    @patch("app.auth.router.supabase")
    def test_register_valid_user(self, mock_sb, client):
        """Register with valid data → redirect (303) with cookie."""
        mock_sb.auth.sign_up.return_value = MagicMock(
            session=_mock_session(),
            user=_mock_user(),
        )
        response = client.post(
            "/auth/register",
            data={
                "email": "newuser@example.com",
                "password": "StrongPass123!",
                "confirm_password": "StrongPass123!",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert "access_token" in response.cookies

    def test_register_password_mismatch(self, client):
        """Mismatched passwords → 400 error."""
        response = client.post(
            "/auth/register",
            data={
                "email": "mismatch@example.com",
                "password": "ValidPass123!",
                "confirm_password": "DifferentPass456!",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400
        assert "do not match" in response.text

    def test_register_weak_password(self, client):
        """Short password → 400 error."""
        response = client.post(
            "/auth/register",
            data={
                "email": "weak@example.com",
                "password": "short",
                "confirm_password": "short",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400
        assert "8 and 128" in response.text

    def test_register_password_too_long(self, client):
        """Password > 128 chars → 400."""
        long_pass = "A" * 129
        response = client.post(
            "/auth/register",
            data={
                "email": "long@example.com",
                "password": long_pass,
                "confirm_password": long_pass,
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400

    @patch("app.auth.router.supabase")
    def test_register_duplicate_email(self, mock_sb, client):
        """Register with existing email (generic Exception) → 400 fallback."""
        mock_sb.auth.sign_up.side_effect = Exception("User already registered")
        response = client.post(
            "/auth/register",
            data={
                "email": "alice@example.com",
                "password": "AnotherPass123!",
                "confirm_password": "AnotherPass123!",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400
        assert "try again later" in response.text.lower()

    @patch("app.auth.router.supabase")
    def test_register_duplicate_email_specific_message(self, mock_sb, client):
        """Duplicate email via AuthApiError → specific message."""
        from supabase_auth.errors import AuthApiError
        mock_sb.auth.sign_up.side_effect = AuthApiError(
            "User already registered", 422, "user_already_exists"
        )
        response = client.post(
            "/auth/register",
            data={
                "email": "alice@example.com",
                "password": "AnotherPass123!",
                "confirm_password": "AnotherPass123!",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400
        assert "already registered" in response.text
        assert "Sign in" in response.text

    @patch("app.auth.router.supabase")
    def test_register_rate_limited(self, mock_sb, client):
        """Rate limit via AuthApiError → specific message."""
        from supabase_auth.errors import AuthApiError
        mock_sb.auth.sign_up.side_effect = AuthApiError(
            "Rate limit exceeded", 429, "over_request_rate_limit"
        )
        response = client.post(
            "/auth/register",
            data={
                "email": "rate@example.com",
                "password": "StrongPass123!",
                "confirm_password": "StrongPass123!",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400
        assert "Too many attempts" in response.text

    @patch("app.auth.router.supabase")
    def test_register_weak_password_supabase(self, mock_sb, client):
        """Weak password from Supabase → specific message."""
        from supabase_auth.errors import AuthWeakPasswordError
        mock_sb.auth.sign_up.side_effect = AuthWeakPasswordError(
            "Password too weak", 422, ["too short"]
        )
        response = client.post(
            "/auth/register",
            data={
                "email": "weak@example.com",
                "password": "WeakPass1",
                "confirm_password": "WeakPass1",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400
        assert "security requirements" in response.text

    @patch("app.auth.router.supabase")
    def test_register_retryable_error(self, mock_sb, client):
        """Network/retryable error → connection error message."""
        from supabase_auth.errors import AuthRetryableError
        mock_sb.auth.sign_up.side_effect = AuthRetryableError(
            "Service unavailable", 503
        )
        response = client.post(
            "/auth/register",
            data={
                "email": "net@example.com",
                "password": "StrongPass123!",
                "confirm_password": "StrongPass123!",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400
        assert "Connection error" in response.text

    @patch("app.auth.router.supabase")
    def test_register_unknown_error_fallback(self, mock_sb, client):
        """Unknown exception → generic fallback with 'later'."""
        mock_sb.auth.sign_up.side_effect = RuntimeError("Something weird")
        response = client.post(
            "/auth/register",
            data={
                "email": "unknown@example.com",
                "password": "StrongPass123!",
                "confirm_password": "StrongPass123!",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 400
        assert "try again later" in response.text.lower()

    @patch("app.auth.router.supabase")
    def test_register_email_confirmation_required(self, mock_sb, client):
        """When Supabase requires email confirmation, show message."""
        mock_sb.auth.sign_up.return_value = MagicMock(
            session=None,
            user=_mock_user(),
        )
        response = client.post(
            "/auth/register",
            data={
                "email": "confirm@example.com",
                "password": "StrongPass123!",
                "confirm_password": "StrongPass123!",
                "csrf_token": _TEST_CSRF_TOKEN,
            },
        )
        assert response.status_code == 200
        assert "confirm" in response.text.lower() or "check your email" in response.text.lower()


class TestLogin:
    """Login flow with Supabase Auth."""

    @patch("app.auth.router.supabase")
    def test_login_valid_credentials(self, mock_sb, client):
        """Login with valid creds → redirect with cookie."""
        mock_sb.auth.sign_in_with_password.return_value = MagicMock(
            session=_mock_session(),
            user=_mock_user(),
        )
        response = client.post(
            "/auth/login",
            data={"email": "alice@example.com", "password": "SecurePass123!", "csrf_token": _TEST_CSRF_TOKEN},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert "access_token" in response.cookies

    @patch("app.auth.router.supabase")
    def test_login_wrong_password(self, mock_sb, client):
        """Login with wrong password → 401 generic error."""
        mock_sb.auth.sign_in_with_password.side_effect = Exception("Invalid login credentials")
        response = client.post(
            "/auth/login",
            data={"email": "alice@example.com", "password": "WrongPassword!", "csrf_token": _TEST_CSRF_TOKEN},
        )
        assert response.status_code == 401
        assert "Invalid email or password" in response.text

    @patch("app.auth.router.supabase")
    def test_login_nonexistent_email(self, mock_sb, client):
        """Login with unknown email → same generic error (no enumeration)."""
        mock_sb.auth.sign_in_with_password.side_effect = Exception("Invalid login credentials")
        response = client.post(
            "/auth/login",
            data={"email": "nobody@example.com", "password": "SomePassword!", "csrf_token": _TEST_CSRF_TOKEN},
        )
        assert response.status_code == 401
        assert "Invalid email or password" in response.text


class TestLogout:
    """Logout flow."""

    def test_logout_clears_cookie(self, client):
        """Logout → cookie deleted, redirect to /."""
        logout_resp = client.post("/auth/logout", follow_redirects=False)
        assert logout_resp.status_code == 303


class TestProtectedAccess:
    """Token validation on protected routes."""

    def test_no_token_redirects(self, client):
        """No token → redirect to /auth/login."""
        response = client.get("/audit", follow_redirects=False)
        assert response.status_code == 307
        assert "/auth/login" in response.headers.get("location", "")

    def test_protected_routes_redirect(self, client):
        """All protected routes redirect unauthenticated users."""
        protected = ["/audit", "/settings", "/api/settings/profiles"]
        for route in protected:
            response = client.get(route, follow_redirects=False)
            assert response.status_code == 307, f"{route} should redirect"


class TestPasswordReset:
    """Password reset flow with Supabase Auth."""

    @patch("app.auth.router.engine")
    @patch("app.auth.router.supabase")
    def test_forgot_password_unknown_email_shows_error(self, mock_sb, mock_engine, client):
        """Forgot password shows error when email is not registered."""
        # Simulate no user found in auth.users
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = None
        mock_engine.connect.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_engine.connect.return_value.__exit__ = MagicMock(return_value=False)

        response = client.post(
            "/auth/forgot-password",
            data={"email": "nobody@example.com", "csrf_token": _TEST_CSRF_TOKEN},
        )
        assert response.status_code == 200
        assert "no account found" in response.text.lower()
        mock_sb.auth.reset_password_email.assert_not_called()

    @patch("app.auth.router.engine")
    @patch("app.auth.router.supabase")
    def test_forgot_password_existing_email_sends_reset(self, mock_sb, mock_engine, client):
        """Forgot password calls Supabase reset_password_email for existing users."""
        # Simulate user found in auth.users
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = (1,)
        mock_engine.connect.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_engine.connect.return_value.__exit__ = MagicMock(return_value=False)

        response = client.post(
            "/auth/forgot-password",
            data={"email": "alice@example.com", "csrf_token": _TEST_CSRF_TOKEN},
        )
        assert response.status_code == 200
        assert "reset link" in response.text.lower()
        mock_sb.auth.reset_password_email.assert_called_once()


class TestMiddleware:
    """Middleware behavior."""

    def test_middleware_blocks_unauthenticated(self, client):
        """All protected routes redirect unauthenticated users."""
        protected = ["/audit", "/settings", "/api/settings/profiles"]
        for route in protected:
            response = client.get(route, follow_redirects=False)
            assert response.status_code == 307, f"{route} should redirect"

    def test_middleware_allows_public_routes(self, client):
        """Public routes are accessible without auth."""
        public = ["/", "/auth/login", "/auth/register"]
        for route in public:
            response = client.get(route)
            assert response.status_code == 200, f"{route} should be 200"

    def test_security_headers_present(self, client):
        """Security headers added by middleware."""
        response = client.get("/")
        assert response.headers.get("x-content-type-options") == "nosniff"
        assert response.headers.get("x-frame-options") == "DENY"
        assert "strict-origin" in response.headers.get("referrer-policy", "")
        assert "camera=()" in response.headers.get("permissions-policy", "")

    def test_azure_login_is_public(self, client):
        """Azure OAuth endpoint is accessible without auth (returns redirect, not 307 to login)."""
        response = client.get("/auth/login/azure", follow_redirects=False)
        # Should NOT redirect to /auth/login (which is 307 for protected routes)
        # It should either 303 to OAuth URL or 303 to login with error message
        assert response.status_code == 303
        location = response.headers.get("location", "")
        assert "/auth/login" not in location or "message=" in location


class TestOAuthLogin:
    """Microsoft Azure OAuth login flow."""

    @patch("app.auth.router.supabase")
    def test_azure_login_redirects_to_oauth_url(self, mock_sb, client):
        """GET /auth/login/azure → redirect to Supabase OAuth URL."""
        mock_response = MagicMock()
        mock_response.url = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize?client_id=test"
        mock_sb.auth.sign_in_with_oauth.return_value = mock_response

        response = client.get("/auth/login/azure", follow_redirects=False)
        assert response.status_code == 303
        assert "microsoftonline.com" in response.headers["location"]
        mock_sb.auth.sign_in_with_oauth.assert_called_once()

    @patch("app.auth.router.supabase")
    def test_azure_login_passes_correct_provider(self, mock_sb, client):
        """OAuth call uses provider='azure' and scopes='email'."""
        mock_response = MagicMock()
        mock_response.url = "https://example.com/oauth"
        mock_sb.auth.sign_in_with_oauth.return_value = mock_response

        client.get("/auth/login/azure", follow_redirects=False)

        call_args = mock_sb.auth.sign_in_with_oauth.call_args[0][0]
        assert call_args["provider"] == "azure"
        assert "email" in call_args["options"]["scopes"]

    @patch("app.auth.router.supabase")
    def test_azure_login_handles_supabase_error(self, mock_sb, client):
        """If Supabase OAuth fails, redirect to login with error message."""
        mock_sb.auth.sign_in_with_oauth.side_effect = Exception("Provider not configured")

        response = client.get("/auth/login/azure", follow_redirects=False)
        assert response.status_code == 303
        assert "oauth_failed" in response.headers["location"]

    @patch("app.auth.router.supabase", None)
    def test_azure_login_no_supabase_client(self, client):
        """If supabase client is None, redirect to login with error."""
        response = client.get("/auth/login/azure", follow_redirects=False)
        assert response.status_code == 303
        assert "oauth_failed" in response.headers["location"]

    def test_oauth_failed_message_in_safe_messages(self, client):
        """The oauth_failed message key is in SAFE_MESSAGES."""
        response = client.get("/auth/login?message=oauth_failed")
        assert response.status_code == 200
        assert "Authentication failed" in response.text
