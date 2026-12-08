import pytest
from unittest.mock import patch
from app.models.api_key import ApiKey
from app.core.api_keys import generate_api_key, hash_api_key


# Minimal TMDL fixtures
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


def _tmdl_files():
    return [
        ("files", ("definition/model.tmdl", _MODEL_TMDL, "application/octet-stream")),
        ("files", ("definition/tables/Sales.tmdl", _TABLE_TMDL, "application/octet-stream")),
    ]


@pytest.fixture
def api_key_pro(db):
    """Create a Pro-plan API key and return (raw_key, key_record)."""
    raw_key, prefix = generate_api_key()
    key = ApiKey(
        user_id="pro-user-123",
        key_hash=hash_api_key(raw_key),
        key_prefix=prefix,
        name="Test Pro Key",
    )
    db.add(key)
    db.commit()
    return raw_key, key


class TestApiV1Audit:
    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="pro")
    def test_audit_json_format(self, mock_plan, client, api_key_pro):
        """POST /api/v1/audit returns JSON with score and violations."""
        raw_key, _ = api_key_pro
        resp = client.post(
            "/api/v1/audit",
            files=_tmdl_files(),
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "score" in data
        assert "violations" in data
        assert "quality_gate" in data

    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="pro")
    def test_audit_sarif_format(self, mock_plan, client, api_key_pro):
        """POST /api/v1/audit?format=sarif returns SARIF 2.1.0."""
        raw_key, _ = api_key_pro
        resp = client.post(
            "/api/v1/audit",
            files=_tmdl_files(),
            data={"format": "sarif"},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == "2.1.0"
        assert "runs" in data

    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="pro")
    def test_audit_html_format(self, mock_plan, client, api_key_pro):
        """POST /api/v1/audit?format=html returns HTML report."""
        raw_key, _ = api_key_pro
        resp = client.post(
            "/api/v1/audit",
            files=_tmdl_files(),
            data={"format": "html"},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")

    def test_no_auth_returns_401(self, client):
        """Request without API key → 401."""
        resp = client.post("/api/v1/audit", files=_tmdl_files())
        assert resp.status_code == 401

    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="starter")
    def test_starter_plan_returns_403(self, mock_plan, client, api_key_pro):
        """Starter plan → 403."""
        raw_key, _ = api_key_pro
        resp = client.post(
            "/api/v1/audit",
            files=_tmdl_files(),
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert resp.status_code == 403

    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="pro")
    def test_no_files_returns_400(self, mock_plan, client, api_key_pro):
        """No files uploaded → 400."""
        raw_key, _ = api_key_pro
        resp = client.post(
            "/api/v1/audit",
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert resp.status_code in (400, 422)

    def test_health_endpoint(self, client):
        """GET /api/v1/health → 200 with status ok."""
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
