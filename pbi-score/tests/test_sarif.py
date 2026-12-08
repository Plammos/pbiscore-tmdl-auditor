import json
from app.engine.sarif import audit_result_to_sarif
from app.engine.audit import AuditResult
from app.engine.rules.naming import NamingViolation
from app.engine.rules.dax import DaxViolation
from app.engine.rules.relationships import RelationshipViolation


def _make_result(naming=None, dax=None, rels=None) -> AuditResult:
    result = AuditResult(
        report_name="Test Model",
        timestamp="2026-03-04T12:00:00",
    )
    result.naming_violations = naming or []
    result.dax_violations = dax or []
    result.relationship_violations = rels or []
    return result


class TestSarifOutput:
    def test_valid_sarif_schema(self):
        """Output must be valid SARIF 2.1.0 structure."""
        result = _make_result()
        sarif = audit_result_to_sarif(result)
        assert sarif["version"] == "2.1.0"
        assert "$schema" in sarif
        assert len(sarif["runs"]) == 1
        assert sarif["runs"][0]["tool"]["driver"]["name"] == "PBIScore"

    def test_naming_violation_mapped(self):
        """Naming violation becomes SARIF result with correct level."""
        violation = NamingViolation(
            rule_id="E-001",
            table="Customers",
            column="CustomerName",
            severity="CRITICAL",
            current_name="CustomerName",
            suggested_prefix="nm_",
            suggested_name="nm_customer",
            message="Column missing prefix",
        )
        result = _make_result(naming=[violation])
        sarif = audit_result_to_sarif(result)

        results = sarif["runs"][0]["results"]
        assert len(results) == 1
        assert results[0]["ruleId"] == "E-001"
        assert results[0]["level"] == "error"  # CRITICAL → error
        assert "CustomerName" in results[0]["message"]["text"]
        assert results[0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "tables/Customers.tmdl"

    def test_dax_violation_mapped(self):
        """DAX violation becomes SARIF result. Advisory violations are excluded."""
        real = DaxViolation(
            rule_id="D-005",
            rec_id="D-005-001",
            table="Sales",
            measure="Total Revenue",
            severity="HIGH",
            message="DIVIDE not used",
            is_advisory=False,
        )
        advisory = DaxViolation(
            rule_id="D-016",
            rec_id="D-016-001",
            table="Sales",
            measure="Avg",
            severity="LOW",
            message="Consider VAR",
            is_advisory=True,
        )
        result = _make_result(dax=[real, advisory])
        sarif = audit_result_to_sarif(result)

        results = sarif["runs"][0]["results"]
        # Advisory should be excluded from SARIF
        assert len(results) == 1
        assert results[0]["ruleId"] == "D-005"

    def test_severity_mapping(self):
        """CRITICAL/HIGH → error, MEDIUM → warning, LOW → note."""
        violations = [
            NamingViolation(rule_id="E-001", table="T", column="C1", severity="CRITICAL",
                          current_name="C1", suggested_prefix="cd_", suggested_name="cd_c1", message=""),
            NamingViolation(rule_id="E-001", table="T", column="C2", severity="HIGH",
                          current_name="C2", suggested_prefix="cd_", suggested_name="cd_c2", message=""),
            NamingViolation(rule_id="E-001", table="T", column="C3", severity="MEDIUM",
                          current_name="C3", suggested_prefix="cd_", suggested_name="cd_c3", message=""),
            NamingViolation(rule_id="E-001", table="T", column="C4", severity="LOW",
                          current_name="C4", suggested_prefix="cd_", suggested_name="cd_c4", message=""),
        ]
        result = _make_result(naming=violations)
        sarif = audit_result_to_sarif(result)
        levels = [r["level"] for r in sarif["runs"][0]["results"]]
        assert levels == ["error", "error", "warning", "note"]

    def test_relationship_violation_mapped(self):
        """Relationship violation becomes SARIF result."""
        violation = RelationshipViolation(
            rule_id="W-003",
            rec_id="W-003-001",
            from_table="Sales",
            from_column="ProductKey",
            to_table="Products",
            to_column="ProductKey",
            severity="HIGH",
            message="M:M relationship detected",
        )
        result = _make_result(rels=[violation])
        sarif = audit_result_to_sarif(result)
        results = sarif["runs"][0]["results"]
        assert len(results) == 1
        assert results[0]["ruleId"] == "W-003"

    def test_sarif_is_valid_json(self):
        """Output serializes to valid JSON."""
        result = _make_result()
        sarif = audit_result_to_sarif(result)
        json_str = json.dumps(sarif)
        parsed = json.loads(json_str)
        assert parsed["version"] == "2.1.0"
