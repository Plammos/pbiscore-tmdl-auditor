# tests/test_api_v1_e2e.py
"""End-to-end tests simulating a real CI/CD pipeline flow."""
import pytest
from unittest.mock import patch
from app.models.api_key import ApiKey
from app.models.audit_profile import AuditProfile
from app.core.api_keys import generate_api_key, hash_api_key


_MODEL_TMDL = b"model Model\n\tculture: pt-BR\n"
_TABLE_TMDL = (
    b"table Sales\n"
    b"\tlineageTag: abc-123\n"
    b"\n"
    b"\tcolumn CustomerName\n"
    b"\t\tdataType: string\n"
    b"\t\tlineageTag: col-123\n"
    b"\t\tsummarizeBy: none\n"
    b"\t\tsourceColumn: CustomerName\n"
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
def pro_setup(db):
    """Create Pro user with API key and profile with quality gate."""
    user_id = "e2e-pro-user"

    # API Key
    raw_key, prefix = generate_api_key()
    key = ApiKey(
        user_id=user_id,
        key_hash=hash_api_key(raw_key),
        key_prefix=prefix,
        name="E2E Key",
    )
    db.add(key)

    # Profile with quality gate
    profile = AuditProfile(
        user_id=user_id,
        name="E2E Profile",
        config={
            "categories": {
                "nomenclature": True,
                "dax": True,
                "relationships": True,
                "governance": True,
            },
            "naming_prefixes": {
                "cd_": "cd_", "nm_": "nm_", "ds_": "ds_", "id_": "id_",
                "dt_": "dt_", "hr_": "hr_", "ts_": "ts_", "fl_": "fl_",
                "qt_": "qt_", "nu_": "nu_", "vl_": "vl_", "pc_": "pc_",
                "c_": "c_", "cg_": "cg_",
            },
            "quality_gate": {
                "enabled": True,
                "min_overall_score": 90,
                "max_critical_violations": 0,
            },
        },
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)

    return {"raw_key": raw_key, "user_id": user_id, "profile_id": profile.id}


class TestE2EFlow:
    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="pro")
    def test_full_pipeline_flow(self, mock_plan, client, pro_setup):
        """Simulate: pipeline sends TMDL -> gets JSON with quality gate -> SARIF -> HTML."""
        raw_key = pro_setup["raw_key"]
        profile_id = pro_setup["profile_id"]

        # 1. JSON audit with quality gate
        resp = client.post(
            "/api/v1/audit",
            files=_tmdl_files(),
            data={"format": "json", "profile_id": profile_id},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "score" in data
        assert "quality_gate" in data
        # CustomerName has no prefix -> should have violations -> score < 90 -> gate fails
        assert data["quality_gate"]["passed"] is False

        # 2. SARIF format
        resp = client.post(
            "/api/v1/audit",
            files=_tmdl_files(),
            data={"format": "sarif"},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert resp.status_code == 200
        sarif = resp.json()
        assert sarif["version"] == "2.1.0"
        assert len(sarif["runs"][0]["results"]) > 0  # has violations

        # 3. HTML format
        resp = client.post(
            "/api/v1/audit",
            files=_tmdl_files(),
            data={"format": "html"},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        assert "PBI Score" in resp.text

    @patch("app.auth.api_key_auth._fetch_plan_for_api", return_value="pro")
    def test_quality_gate_passes_with_low_threshold(self, mock_plan, client, pro_setup, db):
        """Model with low threshold -> quality gate passes."""
        # Update profile to lower threshold
        profile = db.query(AuditProfile).filter(
            AuditProfile.id == pro_setup["profile_id"]
        ).first()
        profile.config = {
            **profile.config,
            "quality_gate": {"enabled": True, "min_overall_score": 10},
        }
        db.commit()

        raw_key = pro_setup["raw_key"]
        resp = client.post(
            "/api/v1/audit",
            files=_tmdl_files(),
            data={"format": "json", "profile_id": pro_setup["profile_id"]},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        data = resp.json()
        # With threshold 10, the model should pass
        assert data["quality_gate"]["passed"] is True
