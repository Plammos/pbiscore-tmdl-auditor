"""Shared fixtures for API, auth, database, and security tests.

After Phase 2 migration: uses Supabase Auth via dependency overrides.
Tests run against in-memory SQLite for AuditProfile data.
Auth dependencies are overridden — each test client identifies its user
via a `test_user_id` cookie, mapped to AuthUser objects in a registry.
"""
import os
import uuid

os.environ.setdefault("COOKIE_SECURE", "false")
os.environ.setdefault("CSRF_SECRET", "test-csrf-secret-for-testing")

import pytest
from fastapi import HTTPException, Request, status
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.core.database import Base, get_db
from app.auth.dependencies import AuthUser, get_current_user_optional, require_auth
from app.main import app

# ── In-memory test database (isolated from production) ──────────────────
_test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(autocommit=False, autoflush=False, bind=_test_engine)


def _override_get_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_get_db

# ── Auth dependency overrides ───────────────────────────────────────────
# Registry maps test_user_id cookie → AuthUser instance.
# Each test client sets its own cookie, so multiple clients can coexist.

_test_users: dict[str, AuthUser] = {}


def _override_get_current_user_optional(request: Request) -> AuthUser | None:
    user_id = request.cookies.get("test_user_id")
    return _test_users.get(user_id) if user_id else None


def _override_require_auth(request: Request) -> AuthUser:
    user = _override_get_current_user_optional(request)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Location": "/auth/login"},
        )
    return user


app.dependency_overrides[get_current_user_optional] = _override_get_current_user_optional
app.dependency_overrides[require_auth] = _override_require_auth


# ── Database lifecycle ──────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _setup_db():
    """Create tables once, clear data between tests.
    Resets rate limiter state BEFORE each test to prevent cross-test 429s.
    Also clears the test user registry.
    """
    _test_users.clear()

    # Reset ALL rate limiters BEFORE each test
    for mod_path in ("app.main", "app.auth.router", "app.api.audit", "app.api.settings", "app.api.v1.audit", "app.api.v1.keys", "app.api.webhooks"):
        try:
            import importlib
            mod = importlib.import_module(mod_path)
            mod.limiter.reset()
        except Exception:
            pass

    # Ensure tables exist (idempotent)
    Base.metadata.create_all(bind=_test_engine)
    yield
    # Clear all data (faster & safer than drop/create with StaticPool)
    with _test_engine.connect() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
        conn.commit()


@pytest.fixture
def db():
    """Provide a test database session."""
    session = _TestSession()
    try:
        yield session
    finally:
        session.close()


# ── Test clients ────────────────────────────────────────────────────────

@pytest.fixture
def csrf_token():
    """Return the test CSRF token for form submissions."""
    return _TEST_CSRF_TOKEN


@pytest.fixture
def client():
    """Unauthenticated test client (includes CSRF cookie for form POSTs)."""
    with TestClient(app, raise_server_exceptions=False) as c:
        c.cookies.set("csrf_token", _TEST_CSRF_TOKEN)
        yield c


@pytest.fixture
def test_user():
    """Create AuthUser A and register in the test registry."""
    user = AuthUser(
        id=str(uuid.uuid4()),
        email="alice@example.com",
        plan="free",
    )
    _test_users[user.id] = user
    return user


@pytest.fixture
def test_user_b():
    """Create AuthUser B and register in the test registry."""
    user = AuthUser(
        id=str(uuid.uuid4()),
        email="bob@example.com",
        plan="free",
    )
    _test_users[user.id] = user
    return user


from app.core.csrf import generate_csrf_token
_TEST_CSRF_TOKEN = generate_csrf_token()


@pytest.fixture
def auth_client(test_user):
    """Authenticated test client for User A (includes CSRF token)."""
    with TestClient(app, raise_server_exceptions=False) as c:
        c.cookies.set("test_user_id", test_user.id)
        c.cookies.set("csrf_token", _TEST_CSRF_TOKEN)
        c.headers["X-CSRF-Token"] = _TEST_CSRF_TOKEN
        yield c


@pytest.fixture
def auth_client_b(test_user_b):
    """Authenticated test client for User B (includes CSRF token)."""
    with TestClient(app, raise_server_exceptions=False) as c:
        c.cookies.set("test_user_id", test_user_b.id)
        c.cookies.set("csrf_token", _TEST_CSRF_TOKEN)
        c.headers["X-CSRF-Token"] = _TEST_CSRF_TOKEN
        yield c


@pytest.fixture
def test_user_pro():
    """Create AuthUser with Pro plan and register in the test registry."""
    user = AuthUser(
        id=str(uuid.uuid4()),
        email="pro@example.com",
        plan="pro",
    )
    _test_users[user.id] = user
    return user


@pytest.fixture
def auth_client_pro(test_user_pro):
    """Authenticated test client for a Pro plan user (includes CSRF token)."""
    with TestClient(app, raise_server_exceptions=False) as c:
        c.cookies.set("test_user_id", test_user_pro.id)
        c.cookies.set("csrf_token", _TEST_CSRF_TOKEN)
        c.headers["X-CSRF-Token"] = _TEST_CSRF_TOKEN
        yield c


@pytest.fixture
def test_user_enterprise():
    """Create AuthUser with Enterprise plan and register in the test registry."""
    user = AuthUser(
        id=str(uuid.uuid4()),
        email="enterprise@example.com",
        plan="enterprise",
    )
    _test_users[user.id] = user
    return user


@pytest.fixture
def auth_client_enterprise(test_user_enterprise):
    """Authenticated test client for an Enterprise plan user (includes CSRF token)."""
    with TestClient(app, raise_server_exceptions=False) as c:
        c.cookies.set("test_user_id", test_user_enterprise.id)
        c.cookies.set("csrf_token", _TEST_CSRF_TOKEN)
        c.headers["X-CSRF-Token"] = _TEST_CSRF_TOKEN
        yield c


# ── TMDL test files ─────────────────────────────────────────────────────

_MODEL_TMDL = b"model Model\n\tculture: pt-BR\n"
_TABLE_TMDL = (
    b"table Sales\n"
    b"\tlineageTag: abc-123\n"
    b"\n"
    b"\tcolumn cd_SalesId\n"
    b"\t\tdataType: int64\n"
    b"\t\tformatString: 0\n"
    b"\t\tlineageTag: col-123\n"
    b"\t\tsummarizeBy: none\n"
    b"\t\tsourceColumn: cd_SalesId\n"
    b"\n"
    b"\tpartition Sales = m\n"
    b"\t\tmode: import\n"
    b"\t\tsource =\n"
    b"\t\t\tlet\n"
    b"\t\t\t\tSource = #\"Source\"\n"
    b"\t\t\tin\n"
    b"\t\t\t\tSource\n"
)


@pytest.fixture
def tmdl_files():
    """Minimal valid TMDL file set for audit upload testing."""
    return [
        ("files", ("definition/model.tmdl", _MODEL_TMDL, "application/octet-stream")),
        ("files", ("definition/tables/Sales.tmdl", _TABLE_TMDL, "application/octet-stream")),
    ]
