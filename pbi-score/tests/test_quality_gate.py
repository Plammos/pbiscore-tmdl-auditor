from app.engine.quality_gate import evaluate_quality_gate
from app.engine.audit import AuditResult, AuditScore
from app.engine.rules.naming import NamingViolation


def _make_result(overall=80.0, naming_violations=None) -> AuditResult:
    result = AuditResult(report_name="Test", timestamp="now")
    result.score = AuditScore(overall=overall, grade="B")
    result.naming_violations = naming_violations or []
    return result


class TestQualityGate:
    def test_no_gate_config_passes(self):
        """No quality_gate in config → always passes."""
        result = _make_result(overall=50)
        gate = evaluate_quality_gate(result, config={})
        assert gate["passed"] is True
        assert gate["rules"] == []

    def test_gate_disabled_passes(self):
        """quality_gate.enabled=false → passes."""
        result = _make_result(overall=50)
        config = {"quality_gate": {"enabled": False, "min_overall_score": 75}}
        gate = evaluate_quality_gate(result, config)
        assert gate["passed"] is True

    def test_score_above_threshold_passes(self):
        """Score above min_overall_score → passes."""
        result = _make_result(overall=80)
        config = {"quality_gate": {"enabled": True, "min_overall_score": 75}}
        gate = evaluate_quality_gate(result, config)
        assert gate["passed"] is True
        assert len(gate["rules"]) == 1
        assert gate["rules"][0]["passed"] is True

    def test_score_below_threshold_fails(self):
        """Score below min_overall_score → fails."""
        result = _make_result(overall=62)
        config = {"quality_gate": {"enabled": True, "min_overall_score": 75}}
        gate = evaluate_quality_gate(result, config)
        assert gate["passed"] is False
        assert gate["rules"][0]["check"] == "min_overall_score"
        assert gate["rules"][0]["threshold"] == 75
        assert gate["rules"][0]["actual"] == 62
        assert gate["rules"][0]["passed"] is False

    def test_critical_violations_zero_tolerance(self):
        """max_critical_violations=0 with 1 critical → fails."""
        violation = NamingViolation(
            rule_id="E-001", table="T", column="C", severity="CRITICAL",
            current_name="C", suggested_prefix="cd_", suggested_name="cd_c", message="",
        )
        result = _make_result(overall=90, naming_violations=[violation])
        config = {"quality_gate": {"enabled": True, "max_critical_violations": 0}}
        gate = evaluate_quality_gate(result, config)
        assert gate["passed"] is False

    def test_null_threshold_skipped(self):
        """max_high_violations=null → that check is skipped."""
        result = _make_result(overall=80)
        config = {"quality_gate": {"enabled": True, "max_high_violations": None}}
        gate = evaluate_quality_gate(result, config)
        assert gate["passed"] is True
        # No rule entry for max_high_violations
        checks = [r["check"] for r in gate["rules"]]
        assert "max_high_violations" not in checks

    def test_multiple_rules_all_must_pass(self):
        """If one rule fails, entire gate fails even if others pass."""
        result = _make_result(overall=80)
        config = {"quality_gate": {
            "enabled": True,
            "min_overall_score": 75,       # passes (80 >= 75)
            "max_critical_violations": 0,   # passes (0 criticals)
        }}
        gate = evaluate_quality_gate(result, config)
        assert gate["passed"] is True

        # Now fail one
        config["quality_gate"]["min_overall_score"] = 90  # fails (80 < 90)
        gate = evaluate_quality_gate(result, config)
        assert gate["passed"] is False
