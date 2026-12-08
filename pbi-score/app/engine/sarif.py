"""Convert AuditResult to SARIF 2.1.0 format for GitHub/Azure DevOps code scanning."""
from __future__ import annotations

from typing import Any

from app.engine.audit import AuditResult

_SARIF_SCHEMA = "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/main/sarif-2.1/schema/sarif-schema-2.1.0.json"

_SEVERITY_MAP = {
    "CRITICAL": "error",
    "HIGH": "error",
    "MEDIUM": "warning",
    "LOW": "note",
}

# Rule catalog for SARIF tool.driver.rules
_RULE_CATALOG = [
    {"id": "E-001", "name": "NamingConvention",
     "shortDescription": {"text": "Column or measure missing required semantic prefix"},
     "defaultConfiguration": {"level": "error"}},
    {"id": "D-005", "name": "DivideSafety",
     "shortDescription": {"text": "Division without DIVIDE function (division by zero risk)"},
     "defaultConfiguration": {"level": "error"}},
    {"id": "D-016", "name": "HardcodedValues",
     "shortDescription": {"text": "Hardcoded filter values in DAX expression"},
     "defaultConfiguration": {"level": "warning"}},
    {"id": "D-020", "name": "ObsoleteFunctions",
     "shortDescription": {"text": "Obsolete DAX function used"},
     "defaultConfiguration": {"level": "warning"}},
    {"id": "D-021", "name": "CalculatedColumns",
     "shortDescription": {"text": "Calculated column detected (prefer Power Query)"},
     "defaultConfiguration": {"level": "warning"}},
    {"id": "D-022", "name": "MissingFormatString",
     "shortDescription": {"text": "Measure missing format string"},
     "defaultConfiguration": {"level": "note"}},
    {"id": "W-003", "name": "ManyToMany",
     "shortDescription": {"text": "Many-to-many relationship detected"},
     "defaultConfiguration": {"level": "error"}},
    {"id": "W-004", "name": "BidirectionalFilter",
     "shortDescription": {"text": "Bidirectional cross-filter relationship"},
     "defaultConfiguration": {"level": "warning"}},
    {"id": "W-005", "name": "FactToFact",
     "shortDescription": {"text": "Direct relationship between fact tables"},
     "defaultConfiguration": {"level": "error"}},
]


def audit_result_to_sarif(result: AuditResult) -> dict[str, Any]:
    """Convert an AuditResult to SARIF 2.1.0 format."""
    sarif_results: list[dict] = []

    # Naming violations
    for v in result.naming_violations:
        msg = f"Column '{v.current_name}' in table '{v.table}': {v.message}" if v.message else f"Column '{v.current_name}' in table '{v.table}' missing prefix. Suggested: {v.suggested_name}"
        sarif_results.append({
            "ruleId": v.rule_id,
            "level": _SEVERITY_MAP.get(v.severity, "note"),
            "message": {"text": msg},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": f"tables/{v.table}.tmdl"},
                    "region": {"startLine": 1},
                }
            }],
        })

    # DAX violations (exclude advisories)
    for v in result.dax_violations:
        if v.is_advisory:
            continue
        sarif_results.append({
            "ruleId": v.rule_id,
            "level": _SEVERITY_MAP.get(v.severity, "note"),
            "message": {"text": v.message or f"DAX issue in measure '{v.measure}' ({v.table})"},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": f"tables/{v.table}.tmdl"},
                    "region": {"startLine": 1},
                }
            }],
        })

    # Relationship violations
    for v in result.relationship_violations:
        sarif_results.append({
            "ruleId": v.rule_id,
            "level": _SEVERITY_MAP.get(v.severity, "note"),
            "message": {"text": v.message or f"Relationship issue: {v.from_table} → {v.to_table}"},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": "model.tmdl"},
                    "region": {"startLine": 1},
                }
            }],
        })

    return {
        "$schema": _SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": "PBIScore",
                    "version": "1.0.0",
                    "informationUri": "https://pbiscore.com",
                    "rules": _RULE_CATALOG,
                }
            },
            "results": sarif_results,
        }],
    }
