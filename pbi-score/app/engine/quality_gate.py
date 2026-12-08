"""Quality gate evaluator for CI/CD pipelines."""
from __future__ import annotations

from typing import Any

from app.engine.audit import AuditResult


def evaluate_quality_gate(result: AuditResult, config: dict) -> dict[str, Any]:
    """Evaluate quality gate rules against audit result.

    Returns:
        {"passed": bool, "rules": [{"check": str, "threshold": num, "actual": num, "passed": bool}]}
    """
    gate_config = config.get("quality_gate", {})
    if not gate_config or not gate_config.get("enabled", False):
        return {"passed": True, "rules": []}

    rules: list[dict] = []
    all_passed = True

    # Check min_overall_score
    if "min_overall_score" in gate_config and gate_config["min_overall_score"] is not None:
        threshold = gate_config["min_overall_score"]
        actual = result.score.overall
        passed = actual >= threshold
        rules.append({"check": "min_overall_score", "threshold": threshold, "actual": actual, "passed": passed})
        if not passed:
            all_passed = False

    # Count violations by severity
    all_violations = list(result.naming_violations)
    all_violations.extend(v for v in result.dax_violations if not v.is_advisory)
    all_violations.extend(result.relationship_violations)

    severity_counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0}
    for v in all_violations:
        sev = getattr(v, "severity", "LOW")
        if sev in severity_counts:
            severity_counts[sev] += 1

    # Check max_critical_violations
    if "max_critical_violations" in gate_config and gate_config["max_critical_violations"] is not None:
        threshold = gate_config["max_critical_violations"]
        actual = severity_counts["CRITICAL"]
        passed = actual <= threshold
        rules.append({"check": "max_critical_violations", "threshold": threshold, "actual": actual, "passed": passed})
        if not passed:
            all_passed = False

    # Check max_high_violations
    if "max_high_violations" in gate_config and gate_config["max_high_violations"] is not None:
        threshold = gate_config["max_high_violations"]
        actual = severity_counts["HIGH"]
        passed = actual <= threshold
        rules.append({"check": "max_high_violations", "threshold": threshold, "actual": actual, "passed": passed})
        if not passed:
            all_passed = False

    return {"passed": all_passed, "rules": rules}
