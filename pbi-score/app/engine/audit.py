"""
Audit Orchestrator — PBI Score Engine
Runs all rules against a parsed model and produces a unified report.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path

from app.engine.extractor import AuditMetadata, extract_from_path
from app.engine.rules.naming import NamingViolation, check_naming_conventions
from app.engine.rules.dax import DaxViolation, check_dax_rules
from app.engine.rules.relationships import RelationshipViolation, check_relationship_rules, check_inactive_usage

# ── NEW: 4-Dimension Weights ──
OVERALL_WEIGHTS = {
    "naming": 0.20,
    "dax": 0.30,
    "relationships": 0.30,
    "governance": 0.20,
}

SEVERITY_RATIO_WEIGHTS = {
    "CRITICAL": 1.20,
    "HIGH": 0.70,
    "MEDIUM": 0.40,
    "LOW": 0.20,
}

# ── FIX: DAX Severity (CRITICAL > HIGH, was inverted) ──
DAX_SEVERITY_WEIGHTS = {
    "CRITICAL": 1.50,
    "HIGH": 1.00,
    "MEDIUM": 0.50,
    "LOW": 0.15,
}

RELATIONSHIP_SEVERITY_PENALTIES = {
    "CRITICAL": 22.0,
    "HIGH": 12.0,
    "MEDIUM": 7.0,
    "LOW": 3.0,
}

# ── NEW: Split penalty dicts (Structure vs Performance) ──
REL_STRUCTURE_PENALTIES = {
    "W-003": 12.0,   # M:M — primarily modeling anti-pattern
    "W-004": 10.0,   # Bidir — equal structural + perf
    "W-005": 12.0,   # Fact-to-Fact — context ambiguity
    "W-006": 2.0,    # Inactive unused — structural only
}

REL_PERFORMANCE_PENALTIES = {
    "W-003": 8.0,    # M:M — 3.2x slower queries
    "W-004": 10.0,   # Bidir — filter propagation overhead
    "W-005": 6.0,    # Fact-to-Fact — secondary perf impact
}

DAX_QUALITY_PENALTIES = {
    "D-030": 1.5,    # FILTER() over table
    "D-031": 1.5,    # Unnecessary iterator
    "D-032": 2.5,    # Nested iterators O(n²)
    "D-033": 2.0,    # Complex measure
    "D-035": 1.0,    # IFERROR
    "D-038": 2.0,    # Branched iterators
    "D-039": 1.0,    # Nested IF chains
}

DAX_PERF_PENALTIES = {
    "D-030": 2.0,    # FILTER() — full materialization
    "D-031": 2.0,    # Unnecessary iterator — row-by-row
    "D-032": 3.0,    # Nested iterators — quadratic
    "D-033": 3.0,    # Complex measure — optimizer overhead
    "D-035": 1.5,    # IFERROR — expression materialization
    "D-038": 3.0,    # Branched iterators — redundant scans
    "D-039": 1.5,    # Nested IF chains — optimizer barrier
}

# ── Sub-score blending weights ──
SUBSCORE_QUALITY_WEIGHT = 0.40
SUBSCORE_PERF_WEIGHT = 0.60


@dataclass
class AuditScore:
    naming: float = 100.0
    dax: float = 100.0
    dax_quality: float = 100.0
    dax_performance: float = 100.0
    relationships: float = 100.0
    rel_structure: float = 100.0
    rel_performance: float = 100.0
    governance: float = 100.0
    overall: float = 100.0
    grade: str = "A"


@dataclass
class DaxStats:
    total_measures: int = 0
    with_var: int = 0
    with_divide: int = 0
    without_description: int = 0
    without_display_folder: int = 0
    without_format_string: int = 0
    calculated_columns: int = 0
    var_pct: float = 0.0
    divide_pct: float = 0.0
    undocumented_pct: float = 0.0
    display_folder_pct: float = 0.0
    format_string_pct: float = 0.0
    calculated_column_pct: float = 0.0


@dataclass
class ScoreDiagnostics:
    methodology_version: str = "3.0"
    overall_weights: dict[str, float] = field(default_factory=lambda: dict(OVERALL_WEIGHTS))
    severity_ratio_weights: dict[str, float] = field(default_factory=lambda: dict(SEVERITY_RATIO_WEIGHTS))
    relationship_rule_counts: dict[str, int] = field(default_factory=dict)
    rel_structure_penalty: float = 0.0
    rel_performance_penalty: float = 0.0
    critical_blockers: int = 0
    dax_quality_penalty: float = 0.0
    dax_perf_penalty: float = 0.0
    dax_complexity_penalty: float = 0.0
    dax_high_cap_applied: bool = False


@dataclass
class AuditResult:
    report_name: str = ""
    timestamp: str = ""
    metadata: AuditMetadata | None = None
    naming_violations: list[NamingViolation] = field(default_factory=list)
    dax_violations: list[DaxViolation] = field(default_factory=list)
    relationship_violations: list[RelationshipViolation] = field(default_factory=list)
    score: AuditScore = field(default_factory=AuditScore)
    dax_stats: DaxStats = field(default_factory=DaxStats)
    score_diagnostics: ScoreDiagnostics = field(default_factory=ScoreDiagnostics)
    enabled_categories: dict = field(default_factory=lambda: {
        "nomenclature": True, "dax": True,
        "relationships": True, "governance": True,
    })


def _compute_grade(overall: float) -> str:
    if overall >= 90:
        return "A"
    elif overall >= 75:
        return "B"
    elif overall >= 60:
        return "C"
    elif overall >= 40:
        return "D"
    return "F"


def _compute_dax_stats(meta: AuditMetadata) -> DaxStats:
    stats = DaxStats(total_measures=meta.total_measures)
    for m in meta.measures_detail:
        expr = (m.get("expression") or "").upper()
        if "VAR " in expr or "VAR\n" in expr:
            stats.with_var += 1
        if "DIVIDE(" in expr or "DIVIDE (" in expr:
            stats.with_divide += 1
        desc = (m.get("description") or "").strip()
        if not desc:
            stats.without_description += 1
        if not (m.get("display_folder") or "").strip():
            stats.without_display_folder += 1
        if not (m.get("format_string") or "").strip():
            stats.without_format_string += 1

    stats.calculated_columns = sum(
        1 for c in meta.columns_detail if c.get("is_calculated")
    )

    if stats.total_measures > 0:
        stats.var_pct = float(round(100 * stats.with_var / stats.total_measures))
        stats.divide_pct = float(round(100 * stats.with_divide / stats.total_measures))
        stats.undocumented_pct = float(round(100 * stats.without_description / stats.total_measures))
        stats.display_folder_pct = float(
            round(100 * stats.without_display_folder / stats.total_measures)
        )
        stats.format_string_pct = float(
            round(100 * stats.without_format_string / stats.total_measures)
        )
    if meta.total_columns > 0:
        stats.calculated_column_pct = float(
            round(100 * stats.calculated_columns / meta.total_columns)
        )
    return stats


def _relationship_penalty(violation: RelationshipViolation) -> float:
    return REL_STRUCTURE_PENALTIES.get(
        violation.rule_id,
        RELATIONSHIP_SEVERITY_PENALTIES.get(violation.severity, 6.0),
    )


def _diminishing_penalty(count: int, per_unit: float) -> float:
    """Apply diminishing returns for repeated same-rule violations.

    First 3 → full penalty, 4-6 → 50%, 7+ → 25%.
    """
    if count <= 3:
        return count * per_unit
    elif count <= 6:
        return 3 * per_unit + (count - 3) * per_unit * 0.5
    else:
        return 3 * per_unit + 3 * per_unit * 0.5 + (count - 6) * per_unit * 0.25


def _measure_complexity_score(expr: str) -> float:
    """Compute complexity score for a DAX expression."""
    if not expr or not expr.strip():
        return 0.0
    lines = len(expr.strip().split("\n"))
    funcs = len(re.findall(r'[A-Z]{2,}\s*\(', expr))
    nesting = max(0, expr.count("(") // 2)
    return round((lines * 0.3) + (funcs * 0.4) + (nesting * 0.3), 1)


def _complexity_factor(complexity_score: float) -> float:
    """Return multiplier for performance penalties based on measure complexity.

    Only complex measures (score >= 20) get amplified.
    Simple/medium measures get base penalty (factor = 1.0).
    """
    if complexity_score < 20:
        return 1.0
    elif complexity_score < 35:
        return 1.3
    elif complexity_score < 50:
        return 1.6
    else:
        return 2.0


def _calculate_scores(
    result: AuditResult,
    enabled_categories: dict | None = None,
) -> tuple[AuditScore, ScoreDiagnostics]:
    if enabled_categories is None:
        enabled_categories = {
            "nomenclature": True, "dax": True,
            "relationships": True, "governance": True,
        }
    score = AuditScore()
    diagnostics = ScoreDiagnostics()
    meta = result.metadata

    # ── Nomenclature (unchanged) ──
    if meta and meta.total_columns > 0:
        valid = meta.total_columns - len(result.naming_violations)
        score.naming = max(0.0, round(float(100 * valid / meta.total_columns), 1))

    # ── DAX: Split into Quality + Performance sub-scores ──
    if meta and meta.total_measures > 0:
        critical = sum(1 for v in result.dax_violations if v.severity == "CRITICAL")
        high = sum(1 for v in result.dax_violations if v.severity == "HIGH")
        medium = sum(1 for v in result.dax_violations if v.severity == "MEDIUM")
        low = sum(1 for v in result.dax_violations if v.severity == "LOW")

        # Base quality from severity ratio
        weighted = (
            critical * DAX_SEVERITY_WEIGHTS["CRITICAL"]
            + high * DAX_SEVERITY_WEIGHTS["HIGH"]
            + medium * DAX_SEVERITY_WEIGHTS["MEDIUM"]
            + low * DAX_SEVERITY_WEIGHTS["LOW"]
        )
        dax_ratio = weighted / meta.total_measures
        dax_quality_raw = max(0.0, 100 * (1 - dax_ratio))

        # Quality penalty from performance-related DAX (with diminishing returns)
        rule_counts: dict[str, int] = {}
        for v in result.dax_violations:
            rule_counts[v.rule_id] = rule_counts.get(v.rule_id, 0) + 1

        quality_penalty = 0.0
        for rule_id, count in rule_counts.items():
            per_unit = DAX_QUALITY_PENALTIES.get(rule_id, 0.0)
            if per_unit > 0:
                quality_penalty += _diminishing_penalty(count, per_unit)
        dax_quality_raw -= quality_penalty
        diagnostics.dax_quality_penalty = round(quality_penalty, 1)

        # Note: Complexity is penalized via D-033 rule violations and
        # performance scoring (complexity factor + global penalty).
        # No separate quality penalty to avoid double-counting.

        # Cap
        if high >= 100:
            dax_quality_raw = 0.0
            diagnostics.dax_high_cap_applied = True
        elif high >= 50:
            dax_quality_raw = min(dax_quality_raw, 30.0)
            diagnostics.dax_high_cap_applied = True

        score.dax_quality = max(0.0, round(float(dax_quality_raw), 1))

        # Performance sub-score — complexity-aware penalties with diminishing returns
        # Layer 1: Per-violation penalty amplified by measure complexity
        measure_complexity: dict[str, float] = {}
        for m in meta.measures_detail:
            measure_complexity[m["name"]] = _measure_complexity_score(
                m.get("expression") or ""
            )

        # Group by rule, compute complexity-weighted penalty per violation
        rule_perf_groups: dict[str, list[float]] = {}
        for v in result.dax_violations:
            base = DAX_PERF_PENALTIES.get(v.rule_id, 0.0)
            if base > 0:
                factor = _complexity_factor(measure_complexity.get(v.measure, 0.0))
                rule_perf_groups.setdefault(v.rule_id, []).append(base * factor)

        perf_penalty = 0.0
        for rule_id, penalties in rule_perf_groups.items():
            avg_weighted = sum(penalties) / len(penalties)
            perf_penalty += _diminishing_penalty(len(penalties), avg_weighted)

        # Layer 2: Global complexity penalty on performance
        all_complexity = sorted(
            [_measure_complexity_score(m.get("expression") or "") for m in meta.measures_detail],
            reverse=True,
        )
        top10_complexity = all_complexity[:10]
        if top10_complexity:
            avg_top10 = sum(top10_complexity) / len(top10_complexity)
            if avg_top10 >= 35:
                perf_penalty += 15.0
            elif avg_top10 >= 25:
                perf_penalty += 10.0
            elif avg_top10 >= 15:
                perf_penalty += 5.0

        diagnostics.dax_perf_penalty = round(perf_penalty, 1)
        score.dax_performance = max(0.0, round(float(100 - perf_penalty), 1))

        # Combined DAX score
        score.dax = round(
            score.dax_quality * SUBSCORE_QUALITY_WEIGHT
            + score.dax_performance * SUBSCORE_PERF_WEIGHT,
            1
        )

    # ── Relationships: Split into Structure + Performance ──
    rule_counts = Counter(v.rule_id for v in result.relationship_violations)
    critical_relationships = sum(1 for v in result.relationship_violations if v.severity == "CRITICAL")
    diagnostics.relationship_rule_counts = dict(rule_counts)
    diagnostics.critical_blockers = critical_relationships

    if meta and meta.total_relationships > 0:
        # Structure sub-score
        struct_points = sum(
            REL_STRUCTURE_PENALTIES.get(v.rule_id,
                RELATIONSHIP_SEVERITY_PENALTIES.get(v.severity, 6.0))
            for v in result.relationship_violations
        )
        struct_ratio = (
            100
            * sum(SEVERITY_RATIO_WEIGHTS.get(v.severity, 0.25) for v in result.relationship_violations)
            / meta.total_relationships
        )
        struct_raw = min(100 - struct_points, 100 - struct_ratio)

        if critical_relationships > 0:
            critical_ratio = critical_relationships / meta.total_relationships
            cap = max(45.0, 90.0 - (critical_ratio * 120))
            struct_raw = min(struct_raw, cap)

        score.rel_structure = max(0.0, round(float(struct_raw), 1))
        diagnostics.rel_structure_penalty = round(float(struct_points), 1)

        # Performance sub-score
        perf_points = sum(
            REL_PERFORMANCE_PENALTIES.get(v.rule_id, 0.0)
            for v in result.relationship_violations
        )
        perf_raw = 100 - perf_points
        if critical_relationships > 0:
            critical_ratio = critical_relationships / meta.total_relationships
            cap = max(40.0, 85.0 - (critical_ratio * 120))
            perf_raw = min(perf_raw, cap)

        score.rel_performance = max(0.0, round(float(perf_raw), 1))
        diagnostics.rel_performance_penalty = round(float(perf_points), 1)

        # Combined Relationship score
        score.relationships = round(
            score.rel_structure * SUBSCORE_QUALITY_WEIGHT
            + score.rel_performance * SUBSCORE_PERF_WEIGHT,
            1
        )

    # ── Governance (rebalanced) ──
    gov_penalty = 0.0
    if meta and meta.total_measures > 0:
        undoc_ratio = result.dax_stats.without_description / meta.total_measures
        gov_penalty += undoc_ratio * 15.0
        no_folder_ratio = result.dax_stats.without_display_folder / meta.total_measures
        gov_penalty += no_folder_ratio * 10.0
        no_format_ratio = result.dax_stats.without_format_string / meta.total_measures
        gov_penalty += no_format_ratio * 20.0
    # RLS is advisory only — informational, does not affect score
    # if not (meta and meta.has_rls): gov_penalty += 15.0
    calc_cols = result.dax_stats.calculated_columns
    total_cols = meta.total_columns if meta else 0
    if total_cols > 0:
        calc_ratio = calc_cols / total_cols
        gov_penalty += min(10.0, calc_ratio * 10.0)
    score.governance = max(25.0, min(100.0, round(float(100 - gov_penalty), 1)))

    # ── Overall: dynamic weight redistribution ──
    active_weights = {}
    for key, w in OVERALL_WEIGHTS.items():
        cat_map = {
            "naming": "nomenclature",
            "dax": "dax",
            "relationships": "relationships",
            "governance": "governance",
        }
        cat_key = cat_map.get(key, key)
        if enabled_categories.get(cat_key, True):
            active_weights[key] = w

    # Redistribute weights proportionally so they sum to 1.0
    total_w = sum(active_weights.values()) or 1.0
    for k in active_weights:
        active_weights[k] = active_weights[k] / total_w

    overall_raw = 0.0
    for key, weight in active_weights.items():
        dim_score = getattr(score, key, 0.0)
        overall_raw += dim_score * weight

    # Softer blocker factor: 0.06 per critical, max 0.25
    if critical_relationships > 0 and enabled_categories.get("relationships", True):
        blocker_factor = min(0.25, 0.06 * critical_relationships)
        overall_raw *= 1 - blocker_factor

    score.overall = round(max(0.0, float(overall_raw)), 1)
    score.grade = _compute_grade(score.overall)
    return score, diagnostics


def run_audit(definition_path: str | Path, config: dict | None = None) -> AuditResult:
    path = Path(definition_path)
    meta = extract_from_path(path)

    # Parse config
    cfg = config or {}
    enabled = cfg.get("categories", {
        "nomenclature": True, "dax": True,
        "relationships": True, "governance": True,
    })
    # Enforce DAX→Governance dependency
    if not enabled.get("dax", True):
        enabled["governance"] = False

    custom_prefixes = cfg.get("naming_prefixes", None)

    result = AuditResult(
        report_name=meta.report_name,
        timestamp=datetime.now().isoformat(),
        metadata=meta,
    )

    if enabled.get("nomenclature", True):
        result.naming_violations = check_naming_conventions(
            meta.columns_detail, custom_prefixes=custom_prefixes
        )
    if enabled.get("dax", True):
        result.dax_violations = check_dax_rules(meta.measures_detail)
    if enabled.get("relationships", True):
        result.relationship_violations = check_relationship_rules(meta.relationships_detail)
        result.relationship_violations.extend(
            check_inactive_usage(meta.relationships_detail, meta.measures_detail)
        )
    result.dax_stats = _compute_dax_stats(meta)
    result.score, result.score_diagnostics = _calculate_scores(result, enabled)
    result.enabled_categories = enabled

    return result


def result_to_dict(result: AuditResult) -> dict:
    dax_real = [v for v in result.dax_violations if not v.is_advisory]
    dax_advisory = [v for v in result.dax_violations if v.is_advisory]
    return {
        "report_name": result.report_name,
        "timestamp": result.timestamp,
        "score": asdict(result.score),
        "score_diagnostics": asdict(result.score_diagnostics),
        "dax_stats": asdict(result.dax_stats),
        "summary": {
            "total_tables": result.metadata.total_tables if result.metadata else 0,
            "total_columns": result.metadata.total_columns if result.metadata else 0,
            "total_measures": result.metadata.total_measures if result.metadata else 0,
            "total_relationships": result.metadata.total_relationships if result.metadata else 0,
            "has_rls": result.metadata.has_rls if result.metadata else False,
            "roles": result.metadata.roles_detail if result.metadata else [],
        },
        "violations": {
            "naming": [asdict(v) for v in result.naming_violations],
            "dax": [asdict(v) for v in dax_real],
            "dax_advisories": [asdict(v) for v in dax_advisory],
            "relationships": [asdict(v) for v in result.relationship_violations],
        },
        "enabled_categories": result.enabled_categories,
        "violation_counts": {
            "naming": len(result.naming_violations),
            "dax": len(dax_real),
            "dax_advisories": len(dax_advisory),
            "relationships": len(result.relationship_violations),
            "total": len(result.naming_violations) + len(dax_real) + len(result.relationship_violations),
        },
    }


def export_json(result: AuditResult, output_path: str | Path) -> Path:
    path = Path(output_path)
    path.write_text(json.dumps(result_to_dict(result), indent=2, ensure_ascii=False), encoding="utf-8")
    return path
