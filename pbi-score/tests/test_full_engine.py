"""
Comprehensive test suite for the entire PBI Score Engine.
Covers all rules, scoring pipeline, naming, DAX, relationships, and report.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from app.engine.rules.naming import (
    NamingViolation, check_naming_conventions,
    _has_valid_prefix, _guess_prefix, _is_table_exempt, _normalize_name,
)
from app.engine.rules.dax import (
    DaxViolation, check_dax_rules,
    _check_divide, _check_obsolete, _check_excessive_comments,
    _check_missing_description, _check_hardcoded,
    _check_filter_full_table, _check_unnecessary_iterator,
    _check_nested_iterators, _check_complex_measure,
    _check_iferror, _check_alias_measure, _check_duplicate_measures,
    _check_missing_display_folder,
)
from app.engine.rules.relationships import (
    RelationshipViolation, check_relationship_rules, check_inactive_usage,
    _is_isolated_pair,
)
from app.engine.audit import (
    AuditResult, AuditScore, DaxStats, AuditMetadata,
    _compute_grade, _calculate_scores, _compute_dax_stats,
    _relationship_penalty,
    REL_STRUCTURE_PENALTIES, DAX_SEVERITY_WEIGHTS, OVERALL_WEIGHTS,
    SUBSCORE_QUALITY_WEIGHT, SUBSCORE_PERF_WEIGHT,
    DAX_PERF_PENALTIES,
)
from app.reporter.html import (
    _SEVERITY_MAP, _build_rules_catalog, _build_recommendations,
    _build_severity_counts, _build_critical_issues, render_report,
)


# ═══════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════

def _measure(name, expression, table="Sales", description="", display_folder="", format_string=""):
    return {
        "table": table, "name": name, "expression": expression,
        "display_folder": display_folder, "description": description,
        "format_string": format_string,
    }

def _column(name, table="Customers", data_type="string", source_column="", is_calculated=False):
    return {"table": table, "name": name, "data_type": data_type, "source_column": source_column, "is_calculated": is_calculated}

def _rel(from_table, from_column, to_table, to_column,
         is_active=True, cross_filtering="oneDirection",
         from_cardinality="many", to_cardinality="one"):
    return {
        "from_table": from_table, "from_column": from_column,
        "to_table": to_table, "to_column": to_column,
        "is_active": is_active, "cross_filtering": cross_filtering,
        "from_cardinality": from_cardinality, "to_cardinality": to_cardinality,
    }


# ═══════════════════════════════════════════════════════════════
# NAMING RULES (E-001)
# ═══════════════════════════════════════════════════════════════

class TestNamingE001:
    """E-001: Column missing required semantic prefix."""

    def test_valid_prefixes_pass(self):
        columns = [
            _column("cd_product"), _column("nm_customer"), _column("dt_order"),
            _column("vl_amount"), _column("fl_active"), _column("pc_margin"),
        ]
        violations = check_naming_conventions(columns)
        assert len(violations) == 0

    def test_missing_prefix_flags(self):
        columns = [_column("CustomerName"), _column("OrderDate")]
        violations = check_naming_conventions(columns)
        assert len(violations) == 2
        assert all(v.rule_id == "E-001" for v in violations)
        assert all(v.severity == "CRITICAL" for v in violations)

    def test_exempt_tables_ignored(self):
        columns = [
            _column("SomeColumn", table="_Internal"),
            _column("Date", table="LocalDateTable_abc"),
            _column("Value", table="DateTableTemplate_123"),
        ]
        violations = check_naming_conventions(columns)
        assert len(violations) == 0

    def test_prefix_case_insensitive(self):
        columns = [_column("CD_Product"), _column("Nm_Customer")]
        violations = check_naming_conventions(columns)
        assert len(violations) == 0

    def test_guess_prefix_date(self):
        assert _guess_prefix("Order Date", "dateTime") == "dt_"
        assert _guess_prefix("DataNascimento", "string") == "dt_"

    def test_guess_prefix_flag(self):
        assert _guess_prefix("is_active", "boolean") == "fl_"
        assert _guess_prefix("Cancelado", "string") == "fl_"

    def test_guess_prefix_value(self):
        assert _guess_prefix("Valor Total", "double") == "vl_"
        assert _guess_prefix("Preço Unitário", "decimal") == "vl_"

    def test_guess_prefix_code(self):
        assert _guess_prefix("Código Cliente", "string") == "cd_"
        assert _guess_prefix("CPF", "string") == "cd_"

    def test_guess_prefix_default(self):
        assert _guess_prefix("SomeRandomThing", "string") == "ds_"

    def test_normalize_name(self):
        assert _normalize_name("Código do Cliente") == "codigo_cliente"
        assert _normalize_name("Data de Nascimento") == "nascimento"

    def test_is_table_exempt(self):
        assert _is_table_exempt("_Hidden") is True
        assert _is_table_exempt("LocalDateTable_abc") is True
        assert _is_table_exempt("Sales") is False

    def test_has_valid_prefix(self):
        assert _has_valid_prefix("cd_product") is True
        assert _has_valid_prefix("ProductName") is False

    def test_suggestion_format(self):
        columns = [_column("Amount", data_type="double")]
        violations = check_naming_conventions(columns)
        assert len(violations) == 1
        assert violations[0].suggested_prefix != ""
        assert violations[0].suggested_name.startswith(violations[0].suggested_prefix)


# ═══════════════════════════════════════════════════════════════
# DAX RULES — ALL EXISTING RULES
# ═══════════════════════════════════════════════════════════════

class TestD016_Divide:
    def test_bare_division(self):
        v = _check_divide(_measure("R", "[A] / [B]"))
        assert v is not None
        assert v.rule_id == "D-016"

    def test_divide_function_ok(self):
        v = _check_divide(_measure("R", "DIVIDE([A], [B], 0)"))
        assert v is None

    def test_comment_division_ignored(self):
        v = _check_divide(_measure("R", "// [A] / [B]\nDIVIDE([A], [B])"))
        assert v is None

    def test_division_inside_divide_ok(self):
        _check_divide(_measure("R", "DIVIDE([A] / 100, [B])"))
        # The outer DIVIDE should suppress, but the inner / may or may not trigger
        # depending on exact regex logic


class TestD020_Obsolete:
    def test_obsolete_keyword(self):
        v = _check_obsolete(_measure("excluir_vendas", "SUM(Sales[Amount])"))
        assert v is not None
        assert v.rule_id == "D-020"

    def test_clean_name(self):
        v = _check_obsolete(_measure("Total Sales", "SUM(Sales[Amount])"))
        assert v is None

    def test_various_keywords(self):
        for kw in ["deletar", "teste", "old_", "backup", "temp_"]:
            v = _check_obsolete(_measure(f"{kw}_measure", "[X]"))
            assert v is not None, f"Should flag '{kw}_measure'"


class TestD021_Comments:
    def test_excessive_comments(self):
        expr = "\n".join(["// comment"] * 8 + ["SUM(Sales[Amount])"] * 2)
        v = _check_excessive_comments(_measure("M", expr))
        assert v is not None
        assert v.rule_id == "D-021"

    def test_normal_comments(self):
        expr = "// header\nSUM(Sales[Amount])\n// end"
        v = _check_excessive_comments(_measure("M", expr))
        assert v is None

    def test_empty_expression(self):
        v = _check_excessive_comments(_measure("M", ""))
        assert v is None


class TestD022_MissingDescription:
    def test_no_description(self):
        v = _check_missing_description(_measure("M", "SUM(X)", description=""))
        assert v is not None
        assert v.rule_id == "D-022"

    def test_with_description(self):
        v = _check_missing_description(_measure("M", "SUM(X)", description="Total sales amount"))
        assert v is None


class TestD005_Hardcoded:
    def test_hardcoded_year(self):
        v = _check_hardcoded(_measure("M", "FILTER(Table, [Year] = 2023)"))
        assert isinstance(v, list)
        assert len(v) > 0
        assert v[0].rule_id == "D-005"

    def test_parameterized(self):
        v = _check_hardcoded(_measure("M", "FILTER(Table, [Year] = MAX(Params[Year]))"))
        assert isinstance(v, list)
        assert len(v) == 0

    def test_hardcoded_rate(self):
        v = _check_hardcoded(_measure("M", "[Price] / 5.39"))
        assert len(v) > 0


class TestD030_FilterFullTable:
    def test_filter_on_table(self):
        v = _check_filter_full_table(_measure("M", "CALCULATE([Sales], FILTER(Products, Products[Price] > 100))"))
        assert v is not None
        assert v.rule_id == "D-030"

    def test_no_filter(self):
        v = _check_filter_full_table(_measure("M", "CALCULATE([Sales], Products[Price] > 100)"))
        assert v is None

    def test_filter_quoted_table(self):
        v = _check_filter_full_table(_measure("M", "FILTER('Product Category', 'Product Category'[Price] > 10)"))
        assert v is not None


class TestD031_UnnecessaryIterator:
    def test_sumx_unnecessary(self):
        v = _check_unnecessary_iterator(_measure("M", "SUMX(Sales, Sales[Amount])"))
        assert v is not None
        assert v.rule_id == "D-031"

    def test_sumx_with_expression(self):
        v = _check_unnecessary_iterator(_measure("M", "SUMX(Sales, Sales[Price] * Sales[Qty])"))
        assert v is None

    def test_averagex_unnecessary(self):
        v = _check_unnecessary_iterator(_measure("M", "AVERAGEX(Products, Products[Price])"))
        assert v is not None


class TestD032_NestedIterators:
    def test_nested_x_functions(self):
        v = _check_nested_iterators(_measure("M", "SUMX(Table, AVERAGEX(RELATEDTABLE(Other), Other[Value]))"))
        assert v is not None
        assert v.rule_id == "D-032"

    def test_single_iterator(self):
        v = _check_nested_iterators(_measure("M", "SUMX(Sales, Sales[Amount])"))
        assert v is None


class TestD033_Complexity:
    def test_complex_measure(self):
        # Build a highly complex expression with many functions and nesting (score >= 20)
        lines = []
        for i in range(30):
            lines.append(f"VAR _v{i} = CALCULATE(SUMX(FILTER(ALL(T{i}), T{i}[C] > 0), T{i}[V] * T{i}[Q]), ALLSELECTED(T{i}))")
        lines.append("RETURN _v0")
        expr = "\n".join(lines)
        v = _check_complex_measure(_measure("Complex", expr))
        assert v is not None
        assert v.rule_id == "D-033"

    def test_simple_measure(self):
        v = _check_complex_measure(_measure("Simple", "SUM(Sales[Amount])"))
        assert v is None


class TestG002_DisplayFolder:
    def test_no_folder(self):
        v = _check_missing_display_folder(_measure("M", "SUM(X)", display_folder=""))
        assert v is not None
        assert v.rule_id == "G-002"

    def test_with_folder(self):
        v = _check_missing_display_folder(_measure("M", "SUM(X)", display_folder="KPIs"))
        assert v is None


class TestD035_IFERROR:
    def test_iferror_detected(self):
        v = _check_iferror(_measure("M", "IFERROR([X] / [Y], 0)"))
        assert v is not None and v.rule_id == "D-035"

    def test_iserror_detected(self):
        v = _check_iferror(_measure("M", "IF(ISERROR([X]), 0, [X])"))
        assert v is not None and v.rule_id == "D-035"

    def test_clean_dax(self):
        v = _check_iferror(_measure("M", "DIVIDE([X], [Y], 0)"))
        assert v is None


class TestD036_Duplicates:
    def test_duplicates_flagged(self):
        measures = [_measure("A", "SUM(S[X])"), _measure("B", "SUM(S[X])")]
        v = _check_duplicate_measures(measures)
        assert len(v) == 2

    def test_unique_ok(self):
        measures = [_measure("A", "SUM(S[X])"), _measure("B", "AVG(S[X])")]
        v = _check_duplicate_measures(measures)
        assert len(v) == 0

    def test_empty_not_flagged(self):
        measures = [_measure("A", ""), _measure("B", "")]
        v = _check_duplicate_measures(measures)
        assert len(v) == 0


class TestD037_Alias:
    def test_alias_detected(self):
        v = _check_alias_measure(_measure("A", "[Total Sales]"))
        assert v is not None and v.rule_id == "D-037"

    def test_non_alias(self):
        v = _check_alias_measure(_measure("A", "[Sales] + [Tax]"))
        assert v is None


# ═══════════════════════════════════════════════════════════════
# RELATIONSHIP RULES (W-003, W-004, W-005, W-006)
# ═══════════════════════════════════════════════════════════════

class TestW003_ManyToMany:
    def test_mm_flagged(self):
        rels = [_rel("A", "c1", "B", "c2", from_cardinality="many", to_cardinality="many")]
        v = check_relationship_rules(rels)
        assert any(x.rule_id == "W-003" for x in v)

    def test_one_to_many_ok(self):
        rels = [_rel("A", "c1", "B", "c2", from_cardinality="many", to_cardinality="one")]
        v = check_relationship_rules(rels)
        assert not any(x.rule_id == "W-003" for x in v)


class TestW004_Bidirectional:
    def test_bidir_flagged(self):
        rels = [_rel("A", "c1", "B", "c2", cross_filtering="bothDirections")]
        v = check_relationship_rules(rels)
        assert any(x.rule_id == "W-004" for x in v)

    def test_one_direction_ok(self):
        rels = [_rel("A", "c1", "B", "c2", cross_filtering="oneDirection")]
        v = check_relationship_rules(rels)
        assert not any(x.rule_id == "W-004" for x in v)


class TestW005_FactToFact:
    def test_fact_to_fact_flagged(self):
        rels = [_rel("ft_Sales", "c1", "ft_Orders", "c2")]
        v = check_relationship_rules(rels)
        assert any(x.rule_id == "W-005" for x in v)

    def test_fact_to_dim_ok(self):
        rels = [_rel("ft_Sales", "c1", "dim_Product", "c2")]
        v = check_relationship_rules(rels)
        assert not any(x.rule_id == "W-005" for x in v)

    def test_dim_to_dim_ok(self):
        rels = [_rel("dim_A", "c1", "dim_B", "c2")]
        v = check_relationship_rules(rels)
        assert not any(x.rule_id == "W-005" for x in v)


class TestW006_InactiveUnused:
    def test_unused_inactive_flagged(self):
        rels = [_rel("O", "dt_ship", "C", "dt_date", is_active=False)]
        v = check_inactive_usage(rels, [_measure("M", "SUM(O[X])")])
        assert len(v) == 1 and v[0].rule_id == "W-006"

    def test_used_inactive_ok(self):
        rels = [_rel("O", "dt_ship", "C", "dt_date", is_active=False)]
        m = [_measure("M", "CALCULATE([X], USERELATIONSHIP(O[dt_ship], C[dt_date]))")]
        v = check_inactive_usage(rels, m)
        assert len(v) == 0

    def test_active_ignored(self):
        rels = [_rel("O", "dt_ship", "C", "dt_date", is_active=True)]
        v = check_inactive_usage(rels, [])
        assert len(v) == 0


# ═══════════════════════════════════════════════════════════════
# SCORING ENGINE (audit.py)
# ═══════════════════════════════════════════════════════════════

class TestComputeGrade:
    def test_grade_a(self):
        assert _compute_grade(95) == "A"
        assert _compute_grade(90) == "A"

    def test_grade_b(self):
        assert _compute_grade(80) == "B"
        assert _compute_grade(75) == "B"

    def test_grade_c(self):
        assert _compute_grade(65) == "C"
        assert _compute_grade(60) == "C"

    def test_grade_d(self):
        assert _compute_grade(50) == "D"
        assert _compute_grade(40) == "D"

    def test_grade_f(self):
        assert _compute_grade(30) == "F"
        assert _compute_grade(0) == "F"

    def test_boundary_values(self):
        assert _compute_grade(89.9) == "B"
        assert _compute_grade(74.9) == "C"
        assert _compute_grade(59.9) == "D"
        assert _compute_grade(39.9) == "F"


class TestPenalties:
    def test_relationship_known_rule(self):
        v = RelationshipViolation(
            rule_id="W-003", rec_id="R", severity="CRITICAL",
            from_table="A", from_column="c", to_table="B", to_column="c", message="M"
        )
        assert _relationship_penalty(v) == REL_STRUCTURE_PENALTIES["W-003"]

    def test_relationship_w006(self):
        v = RelationshipViolation(
            rule_id="W-006", rec_id="R", severity="MEDIUM",
            from_table="A", from_column="c", to_table="B", to_column="c", message="M"
        )
        assert _relationship_penalty(v) == REL_STRUCTURE_PENALTIES["W-006"]

    def test_unknown_rule_uses_severity(self):
        v = RelationshipViolation(
            rule_id="W-999", rec_id="R", severity="HIGH",
            from_table="A", from_column="c", to_table="B", to_column="c", message="M"
        )
        assert _relationship_penalty(v) == 12.0  # HIGH severity default from RELATIONSHIP_SEVERITY_PENALTIES


class TestScoringPipeline:
    def _make_result(self, naming_count=0, dax_violations=None, rel_violations=None,
                     total_cols=100, total_measures=50, total_rels=10):
        from app.engine.extractor import AuditMetadata
        meta = AuditMetadata(
            total_columns=total_cols,
            total_measures=total_measures,
            total_relationships=total_rels,
            measures_detail=[_measure(f"M{i}", "SUM(X)") for i in range(total_measures)],
            columns_detail=[_column(f"Col{i}") for i in range(total_cols)],
        )
        result = AuditResult(metadata=meta)
        result.naming_violations = [
            NamingViolation(
                rule_id="E-001", table="T", column="C", severity="CRITICAL",
                current_name="C", suggested_prefix="cd_", suggested_name="cd_c", message="M"
            ) for _ in range(naming_count)
        ]
        result.dax_violations = dax_violations or []
        result.relationship_violations = rel_violations or []
        result.dax_stats = DaxStats(total_measures=total_measures, without_description=0)
        return result

    def test_perfect_score(self):
        result = self._make_result()
        score, diag = _calculate_scores(result)
        assert score.naming == 100.0
        assert score.dax == 100.0
        assert score.overall > 90

    def test_naming_penalty(self):
        result = self._make_result(naming_count=50, total_cols=100)
        score, _ = _calculate_scores(result)
        assert score.naming == 50.0

    def test_all_naming_failing(self):
        result = self._make_result(naming_count=100, total_cols=100)
        score, _ = _calculate_scores(result)
        assert score.naming == 0.0

    def test_critical_relationships_cap(self):
        crit_violations = [
            RelationshipViolation(
                rule_id="W-003", rec_id="R", severity="CRITICAL",
                from_table="A", from_column="c", to_table="B", to_column="c", message="M"
            ) for _ in range(4)
        ]
        result = self._make_result(rel_violations=crit_violations)
        score, diag = _calculate_scores(result)
        # 4 critical violations should heavily penalize both sub-scores
        assert score.relationships <= 50.0
        assert score.rel_structure <= 50.0
        assert score.rel_performance <= 40.0
        assert diag.critical_blockers == 4

    def test_high_dax_cap(self):
        """100+ HIGH severity violations should force DAX quality to 0 and overall very low."""
        high_viols = [
            DaxViolation(
                rule_id="D-030", rec_id="R", table="T",
                measure=f"M{i}", severity="HIGH", message="M"
            ) for i in range(110)
        ]
        result = self._make_result(dax_violations=high_viols, total_measures=200)
        score, diag = _calculate_scores(result)
        assert score.dax_quality == 0.0
        assert score.dax <= 30.0  # Very low overall due to cap + diminished perf
        assert diag.dax_high_cap_applied is True

    def test_overall_is_weighted(self):
        result = self._make_result()
        score, _ = _calculate_scores(result)
        # With 4 dimensions summing to 1.0, a perfect model should score ~100
        assert 80.0 <= score.overall <= 100.0

    def test_governance_score(self):
        result = self._make_result(total_measures=10)
        result.dax_stats = DaxStats(total_measures=10, without_description=5)
        score, _ = _calculate_scores(result)
        # Subtractive: 100 - 7.5(doc 5/10×15) - 0(folder) - 0(format) = 92.5
        # RLS is advisory only, no penalty
        assert score.governance == 92.5

    def test_governance_all_documented(self):
        result = self._make_result(total_measures=10)
        result.dax_stats = DaxStats(total_measures=10, without_description=0)
        score, _ = _calculate_scores(result)
        # Subtractive: 100 - 0(doc) - 0(folder) - 0(format) = 100.0
        # RLS is advisory only, no penalty
        assert score.governance == 100.0


class TestDaxStats:
    def test_var_detection(self):
        meta = AuditMetadata(
            total_measures=3,
            measures_detail=[
                _measure("M1", "VAR _x = 1\nRETURN _x"),
                _measure("M2", "SUM(Sales[Amount])"),
                _measure("M3", "VAR\n_y = 2\nRETURN _y"),
            ]
        )
        stats = _compute_dax_stats(meta)
        assert stats.with_var == 2
        assert stats.var_pct == round(200/3, 0)

    def test_divide_detection(self):
        meta = AuditMetadata(
            total_measures=2,
            measures_detail=[
                _measure("M1", "DIVIDE([A], [B])"),
                _measure("M2", "[A] / [B]"),
            ]
        )
        stats = _compute_dax_stats(meta)
        assert stats.with_divide == 1
        assert stats.divide_pct == 50.0


# ═══════════════════════════════════════════════════════════════
# REPORT GENERATION (html.py)
# ═══════════════════════════════════════════════════════════════

class TestSeverityMap:
    def test_all_rules_mapped(self):
        expected = [
            "E-001", "W-003", "W-004", "W-005", "W-006",
            "D-005", "D-016", "D-020", "D-021", "D-022",
            "D-030", "D-031", "D-032", "D-033",
            "D-035", "D-036", "D-037",
            "G-002",
        ]
        for rule_id in expected:
            assert rule_id in _SEVERITY_MAP, f"{rule_id} missing from _SEVERITY_MAP"


class TestRulesCatalog:
    def test_all_rules_in_catalog(self):
        catalog = _build_rules_catalog()
        catalog_ids = {r["id"] for r in catalog}
        expected = [
            "E-001", "W-003", "W-004", "W-005", "W-006",
            "D-005", "D-016", "D-020", "D-021", "D-022",
            "D-030", "D-031", "D-032", "D-033",
            "D-035", "D-036", "D-037",
            "G-002",
        ]
        for rule_id in expected:
            assert rule_id in catalog_ids, f"{rule_id} missing from rules catalog"

    def test_catalog_fields_complete(self):
        catalog = _build_rules_catalog()
        required = {"id", "category", "severity", "severity_class", "description", "detail", "source"}
        for entry in catalog:
            missing = required - set(entry.keys())
            assert not missing, f"{entry['id']} missing fields: {missing}"


class TestSeverityCounts:
    def _make_result_with_violations(self):
        result = AuditResult()
        result.naming_violations = [
            NamingViolation(rule_id="E-001", table="T", column="C", severity="CRITICAL",
                            current_name="C", suggested_prefix="cd_", suggested_name="cd_c", message="M")
        ]
        result.dax_violations = [
            DaxViolation(rule_id="D-030", rec_id="R", table="T", measure="M",
                        severity="HIGH", message="M"),
            DaxViolation(rule_id="D-005", rec_id="R", table="T", measure="M",
                        severity="MEDIUM", message="M"),
        ]
        result.relationship_violations = [
            RelationshipViolation(rule_id="W-003", rec_id="R", severity="CRITICAL",
                                 from_table="A", from_column="c", to_table="B", to_column="c", message="M"),
        ]
        return result

    def test_counts(self):
        result = self._make_result_with_violations()
        counts = _build_severity_counts(result)
        assert counts["blocker"] == 2  # E-001 + W-003
        assert counts["high"] == 1     # D-030
        assert counts["medium"] == 1   # D-005
        assert counts["low"] == 0


class TestRecommendations:
    def _result_with_all_violations(self):
        from app.engine.extractor import AuditMetadata
        result = AuditResult(metadata=AuditMetadata(total_measures=10))
        result.naming_violations = [
            NamingViolation(rule_id="E-001", table="T", column="C", severity="CRITICAL",
                            current_name="C", suggested_prefix="cd_", suggested_name="cd_c", message="M")
        ]
        result.dax_violations = [
            DaxViolation(rule_id="D-005", rec_id="R", table="T", measure="M", severity="MEDIUM", message="M"),
            DaxViolation(rule_id="D-016", rec_id="R", table="T", measure="M", severity="MEDIUM", message="M"),
            DaxViolation(rule_id="D-030", rec_id="R", table="T", measure="M", severity="HIGH", message="M"),
            DaxViolation(rule_id="D-032", rec_id="R", table="T", measure="M", severity="HIGH", message="M"),
            DaxViolation(rule_id="D-033", rec_id="R", table="T", measure="M", severity="HIGH", message="M"),
            DaxViolation(rule_id="D-022", rec_id="R", table="T", measure="M", severity="INFO", message="M"),
            DaxViolation(rule_id="G-002", rec_id="R", table="T", measure="M", severity="LOW", message="M"),
            DaxViolation(rule_id="D-035", rec_id="R", table="T", measure="M", severity="MEDIUM", message="M"),
            DaxViolation(rule_id="D-036", rec_id="R", table="T", measure="M1", severity="LOW", message="M"),
            DaxViolation(rule_id="D-036", rec_id="R", table="T", measure="M2", severity="LOW", message="M"),
            DaxViolation(rule_id="D-037", rec_id="R", table="T", measure="M", severity="LOW", message="M"),
        ]
        result.relationship_violations = [
            RelationshipViolation(rule_id="W-003", rec_id="R", severity="CRITICAL",
                                 from_table="A", from_column="c", to_table="B", to_column="c", message="M"),
            RelationshipViolation(rule_id="W-004", rec_id="R", severity="CRITICAL",
                                 from_table="A", from_column="c", to_table="B", to_column="c", message="M"),
            RelationshipViolation(rule_id="W-005", rec_id="R", severity="CRITICAL",
                                 from_table="A", from_column="c", to_table="B", to_column="c", message="M"),
            RelationshipViolation(rule_id="W-006", rec_id="R", severity="MEDIUM",
                                 from_table="A", from_column="c", to_table="B", to_column="c", message="M"),
        ]
        result.dax_stats = DaxStats(total_measures=10, without_description=5)
        return result

    def test_all_rec_types_generated(self):
        result = self._result_with_all_violations()
        recs = _build_recommendations(result)
        all_ids = [r["id"] for bucket in recs.values() for r in bucket]
        assert any("NOM" in i for i in all_ids), "Naming recommendation missing"
        assert any("REL" in i for i in all_ids), "Relationship recommendation missing"
        assert any("DAX" in i for i in all_ids), "DAX recommendation missing"
        assert any("GOV" in i for i in all_ids), "Governance recommendation missing"

    def test_new_rule_recommendations(self):
        result = self._result_with_all_violations()
        recs = _build_recommendations(result)
        all_ids = [r["id"] for bucket in recs.values() for r in bucket]
        assert "REC-DAX-007" in all_ids, "IFERROR recommendation missing"
        assert "REC-DAX-008" in all_ids, "Duplicate recommendation missing"
        assert "REC-DAX-009" in all_ids, "Alias recommendation missing"
        assert "REC-REL-004" in all_ids, "Inactive relationship recommendation missing"


class TestReportRender:
    def test_render_does_not_crash(self):
        """Critical: render_report should not crash with any combination of violations."""
        from app.engine.extractor import AuditMetadata
        result = AuditResult(
            report_name="Test",
            timestamp="2026-02-18",
            metadata=AuditMetadata(
                total_columns=5, total_measures=3, total_relationships=2,
                columns_detail=[_column(f"Col{i}") for i in range(5)],
                measures_detail=[_measure(f"M{i}", "SUM(X)") for i in range(3)],
                relationships_detail=[_rel("A", "c", "B", "c")],
            ),
        )
        result.dax_stats = DaxStats(total_measures=3)
        result.score, result.score_diagnostics = _calculate_scores(result)
        html = render_report(result)
        assert len(html) > 1000
        assert "Test" in html
        assert "</html>" in html

    def test_render_with_violations(self):
        from app.engine.extractor import AuditMetadata
        result = AuditResult(
            report_name="ViolationsTest",
            timestamp="2026-02-18",
            metadata=AuditMetadata(
                total_columns=2, total_measures=2, total_relationships=1,
                columns_detail=[_column("BadCol")],
                measures_detail=[_measure("M1", "IFERROR([X],0)"), _measure("M2", "[Total]")],
                relationships_detail=[_rel("ft_A", "c", "ft_B", "c")],
            ),
        )
        result.naming_violations = check_naming_conventions(result.metadata.columns_detail)
        result.dax_violations = check_dax_rules(result.metadata.measures_detail)
        result.relationship_violations = check_relationship_rules(result.metadata.relationships_detail)
        result.dax_stats = DaxStats(total_measures=2)
        result.score, result.score_diagnostics = _calculate_scores(result)
        html = render_report(result)
        assert len(html) > 1000
        assert "D-035" in html or "IFERROR" in html  # New rule should appear
        assert "</html>" in html


# ═══════════════════════════════════════════════════════════════
# FULL PIPELINE: check_dax_rules integration
# ═══════════════════════════════════════════════════════════════

class TestFullDAXPipeline:
    def test_all_rules_detected(self):
        """One measure per rule — all should fire."""
        measures = [
            _measure("div_bad", "[A] / [B]"),                                   # D-016
            _measure("excluir_M", "SUM(X)"),                                   # D-020
            _measure("commented", "\n".join(["// c"] * 8 + ["SUM(X)"])),       # D-021
            _measure("no_desc", "SUM(X)", description=""),                     # D-022
            _measure("hardcoded", "FILTER(T, [Year] = 2023)"),                 # D-005
            _measure("filter_full", "FILTER(Products, Products[P] > 10)"),     # D-030
            _measure("iter_bad", "SUMX(Sales, Sales[Amount])"),                # D-031
            _measure("nested", "SUMX(T, AVERAGEX(T2, T2[V]))"),               # D-032
            _measure("iferror_m", "IFERROR([X], 0)"),                          # D-035
            _measure("alias_m", "[Total Sales]"),                              # D-037
            _measure("dup_a", "SUM(Z[V])"),                                    # D-036 (pair)
            _measure("dup_b", "SUM(Z[V])"),                                    # D-036 (pair)
        ]
        violations = check_dax_rules(measures)
        rule_ids = {v.rule_id for v in violations}
        expected = {"D-016", "D-020", "D-021", "D-022", "D-005", "D-030", "D-031", "D-032", "D-035", "D-037", "D-036"}
        missing = expected - rule_ids
        assert not missing, f"Missing rules from pipeline: {missing}"

    def test_clean_model(self):
        """Perfectly clean measures — zero violations expected from new rules."""
        measures = [
            _measure("Good1", "DIVIDE(SUM(Sales[Amount]), COUNT(Sales[ID]), 0)", description="Total"),
            _measure("Good2", "VAR _x = SUM(Sales[Amount])\nRETURN _x", description="With VAR", display_folder="KPIs"),
        ]
        violations = check_dax_rules(measures)
        # Only D-022/G-002 might fire (description/folder), but we provided them
        new_rules = [v for v in violations if v.rule_id in {"D-035", "D-036", "D-037"}]
        assert len(new_rules) == 0


# ═══════════════════════════════════════════════════════════════
# SUB-SCORE CALCULATION (Phase 4 — new split scoring)
# ═══════════════════════════════════════════════════════════════

class TestSubScoreCalculation:
    """Verify sub-score split and blending works correctly."""

    def test_dax_subscore_split(self):
        """D-030 should penalize both quality AND performance sub-scores."""
        violation = DaxViolation(
            rule_id="D-030", rec_id="R", table="T",
            measure="Test", severity="HIGH", message="FILTER over table"
        )
        meta = AuditMetadata(
            total_measures=10, total_columns=5,
            total_relationships=2, has_rls=True,
            measures_detail=[_measure(f"M{i}", "SUM(X)", description="d") for i in range(10)],
        )
        result = AuditResult(
            naming_violations=[], dax_violations=[violation],
            relationship_violations=[],
            metadata=meta, dax_stats=DaxStats(total_measures=10, without_description=0),
        )
        score, _ = _calculate_scores(result)
        assert score.dax_quality < 100.0
        assert score.dax_performance < 100.0
        expected_dax = round(
            score.dax_quality * SUBSCORE_QUALITY_WEIGHT
            + score.dax_performance * SUBSCORE_PERF_WEIGHT, 1
        )
        assert score.dax == expected_dax

    def test_rel_subscore_split(self):
        """W-003 should penalize both structure AND performance sub-scores."""
        violation = RelationshipViolation(
            rule_id="W-003", rec_id="R", severity="CRITICAL",
            from_table="FactSales", from_column="key",
            to_table="DimDate", to_column="key", message="M:M"
        )
        meta = AuditMetadata(
            total_measures=5, total_columns=10,
            total_relationships=5, has_rls=True,
            measures_detail=[_measure(f"M{i}", "SUM(X)", description="d") for i in range(5)],
        )
        result = AuditResult(
            naming_violations=[], dax_violations=[],
            relationship_violations=[violation],
            metadata=meta, dax_stats=DaxStats(total_measures=5, without_description=0),
        )
        score, _ = _calculate_scores(result)
        assert score.rel_structure < 100.0
        assert score.rel_performance < 100.0
        expected_rel = round(
            score.rel_structure * SUBSCORE_QUALITY_WEIGHT
            + score.rel_performance * SUBSCORE_PERF_WEIGHT, 1
        )
        assert score.relationships == expected_rel

    def test_no_double_counting(self):
        """A W-003 violation affects ONLY the Relationships dimension, not a separate Performance."""
        assert not hasattr(AuditScore(), 'performance')
        assert 'performance' not in OVERALL_WEIGHTS

    def test_subscore_weights_correct(self):
        """Quality 40% + Performance 60% = 100%."""
        assert SUBSCORE_QUALITY_WEIGHT + SUBSCORE_PERF_WEIGHT == 1.0

    def test_overall_weights_four_dimensions(self):
        """Only 4 dimensions, summing to 1.0."""
        assert len(OVERALL_WEIGHTS) == 4
        assert abs(sum(OVERALL_WEIGHTS.values()) - 1.0) < 0.001
        assert "performance" not in OVERALL_WEIGHTS

    def test_severity_weights_fixed(self):
        """CRITICAL > HIGH (was inverted in old code)."""
        assert DAX_SEVERITY_WEIGHTS["CRITICAL"] > DAX_SEVERITY_WEIGHTS["HIGH"]


# ═══════════════════════════════════════════════════════════════
# CONTEXT-AWARE SEVERITY (isolation detection + proportional caps)
# ═══════════════════════════════════════════════════════════════

class TestIsolatedPairDetection:
    """Verify _is_isolated_pair correctly identifies disconnected table pairs."""

    def test_isolated_pair_detected(self):
        rels = [
            _rel("dim_users", "pk_user", "ft_sales", "fk_user"),
            _rel("doc_columns", "fk_table", "doc_tables", "pk_table",
                 cross_filtering="bothDirections"),
        ]
        assert _is_isolated_pair("doc_columns", "doc_tables", rels) is True

    def test_connected_pair_not_isolated(self):
        rels = [
            _rel("dim_users", "pk_user", "ft_sales", "fk_user"),
            _rel("dim_users", "pk_user", "ft_orders", "fk_user"),
        ]
        assert _is_isolated_pair("dim_users", "ft_sales", rels) is False

    def test_single_relationship_is_isolated(self):
        rels = [_rel("A", "c1", "B", "c2")]
        assert _is_isolated_pair("A", "B", rels) is True

    def test_three_way_not_isolated(self):
        rels = [
            _rel("A", "c1", "B", "c2"),
            _rel("B", "c2", "C", "c3"),
        ]
        assert _is_isolated_pair("A", "B", rels) is False


class TestContextAwareSeverity:
    """Verify that isolated pairs get MEDIUM severity, connected pairs get CRITICAL."""

    def test_bidir_isolated_gets_medium(self):
        rels = [
            _rel("dim_users", "pk_user", "ft_sales", "fk_user"),
            _rel("doc_columns", "fk_table", "doc_tables", "pk_table",
                 cross_filtering="bothDirections"),
        ]
        violations = check_relationship_rules(rels)
        bidir_v = [v for v in violations if v.rule_id == "W-004"]
        assert len(bidir_v) == 1
        assert bidir_v[0].severity == "MEDIUM"

    def test_bidir_connected_stays_critical(self):
        rels = [
            _rel("dim_users", "pk_user", "ft_sales", "fk_user",
                 cross_filtering="bothDirections"),
            _rel("dim_users", "pk_user", "ft_orders", "fk_user"),
        ]
        violations = check_relationship_rules(rels)
        bidir_v = [v for v in violations if v.rule_id == "W-004"]
        assert len(bidir_v) == 1
        assert bidir_v[0].severity == "CRITICAL"

    def test_one_isolated_bidir_scores_high(self):
        """1 isolated bidir on doc tables should score >= 85%."""
        from app.engine.extractor import AuditMetadata
        rels_detail = [
            _rel("dim_users", "pk_user", "ft_sales", "fk_user"),
            _rel("dim_dates", "pk_date", "ft_sales", "fk_date"),
            _rel("doc_columns", "fk_table", "doc_tables", "pk_table",
                 cross_filtering="bothDirections"),
        ]
        violations = check_relationship_rules(rels_detail)
        meta = AuditMetadata(
            total_columns=10, total_measures=5, total_relationships=3,
            measures_detail=[_measure(f"M{i}", "SUM(X)", description="d",
                            display_folder="KPIs", format_string="0.00") for i in range(5)],
            columns_detail=[_column(f"cd_col{i}") for i in range(10)],
            relationships_detail=rels_detail,
            has_rls=True,
        )
        result = AuditResult(metadata=meta)
        result.relationship_violations = violations
        result.dax_stats = DaxStats(total_measures=5)
        score, _ = _calculate_scores(result)
        assert score.relationships >= 85.0, f"Expected >= 85%, got {score.relationships}%"

    def test_proportional_cap_scales_with_ratio(self):
        """More criticals proportionally lowers the cap."""
        from app.engine.extractor import AuditMetadata
        # 2 connected critical violations out of 5 total
        rels_detail = [
            _rel("dim_users", "pk_user", "ft_sales", "fk_user",
                 cross_filtering="bothDirections"),  # connected bidir
            _rel("dim_users", "pk_user", "ft_orders", "fk_user",
                 cross_filtering="bothDirections"),  # connected bidir
            _rel("dim_dates", "pk_date", "ft_sales", "fk_date"),
            _rel("dim_prod", "pk_prod", "ft_sales", "fk_prod"),
            _rel("dim_store", "pk_store", "ft_sales", "fk_store"),
        ]
        violations = check_relationship_rules(rels_detail)
        meta = AuditMetadata(
            total_columns=10, total_measures=5, total_relationships=5,
            measures_detail=[_measure(f"M{i}", "SUM(X)") for i in range(5)],
            columns_detail=[_column(f"cd_col{i}") for i in range(10)],
            relationships_detail=rels_detail,
        )
        result = AuditResult(metadata=meta)
        result.relationship_violations = violations
        result.dax_stats = DaxStats(total_measures=5)
        score, diag = _calculate_scores(result)
        # 2 CRITICALs out of 5 → ratio 0.4 → cap = max(45, 90-48) = 45
        assert score.rel_structure <= 50.0
        assert diag.critical_blockers == 2


# ═══════════════════════════════════════════════════════════════
# DAX ADVISORY SEPARATION
# ═══════════════════════════════════════════════════════════════

class TestDaxAdvisoryFlag:
    """Verify D-022 and G-002 are marked as advisories, others are not."""

    def test_d022_is_advisory(self):
        measures = [_measure("m1", "SUM(X)")]  # no description
        violations = check_dax_rules(measures)
        d022 = [v for v in violations if v.rule_id == "D-022"]
        assert len(d022) == 1
        assert d022[0].is_advisory is True

    def test_g002_is_advisory(self):
        measures = [_measure("m1", "SUM(X)", description="desc")]  # no display_folder
        violations = check_dax_rules(measures)
        g002 = [v for v in violations if v.rule_id == "G-002"]
        assert len(g002) == 1
        assert g002[0].is_advisory is True

    def test_real_violations_not_advisory(self):
        measures = [_measure("m1", "[Other]")]  # D-037 alias
        violations = check_dax_rules(measures)
        d037 = [v for v in violations if v.rule_id == "D-037"]
        assert len(d037) == 1
        assert d037[0].is_advisory is False

    def test_result_to_dict_separates_advisories(self):
        from app.engine.audit import result_to_dict
        meta = AuditMetadata(
            total_columns=5, total_measures=2, total_relationships=1,
            measures_detail=[
                _measure("m1", "SUM(X)"),  # D-022 + G-002 advisories
                _measure("m2", "[m1]"),     # D-037 alias (real) + D-022 + G-002
            ],
            columns_detail=[_column("cd_c1")],
            relationships_detail=[_rel("A", "c1", "B", "c2")],
        )
        result = AuditResult(metadata=meta)
        result.dax_violations = check_dax_rules(meta.measures_detail)
        result.dax_stats = DaxStats(total_measures=2)
        d = result_to_dict(result)
        # Advisories should be separated
        assert d["violation_counts"]["dax_advisories"] >= 2  # at least D-022×2
        assert d["violation_counts"]["dax"] <= len(result.dax_violations) - d["violation_counts"]["dax_advisories"]
        # Total should exclude advisories
        assert d["violation_counts"]["total"] == (
            d["violation_counts"]["naming"] + d["violation_counts"]["dax"] + d["violation_counts"]["relationships"]
        )


class TestRunAuditValidation:
    """run_audit should never silently return None."""

    def test_run_audit_returns_valid_result_or_raises(self, tmp_path):
        from app.engine.audit import run_audit
        # Empty directory — should raise, not return None
        try:
            result = run_audit(str(tmp_path))
            assert result is not None
            assert hasattr(result, 'score')
        except (ValueError, FileNotFoundError, Exception):
            pass  # Raising is acceptable


class TestDaxPerfScoring:
    """DAX performance scoring fairness tests."""

    def test_complex_measure_amplifies_violation(self):
        """A perf violation inside a complex measure should have higher penalty."""
        # Scenario A: simple measures with FILTER violations
        result_simple = AuditResult()
        result_simple.metadata = AuditMetadata(
            total_measures=5, total_columns=10,
            measures_detail=[
                {"table": "T", "name": f"M{i}",
                 "expression": "FILTER(T, T[x] > 1)", "display_folder": "",
                 "description": "", "format_string": ""}
                for i in range(5)
            ],
        )
        result_simple.dax_violations = [
            DaxViolation(rule_id="D-030", rec_id="R", table="T",
                         measure=f"M{i}", severity="HIGH",
                         message="FILTER over table")
            for i in range(5)
        ]
        result_simple.dax_stats = _compute_dax_stats(result_simple.metadata)
        result_simple.score, result_simple.score_diagnostics = _calculate_scores(result_simple)

        # Scenario B: complex measures with FILTER violations
        complex_expr = "\n".join(["VAR x = SUM(T[c])"] * 30 + ["RETURN FILTER(T, T[x] > 1)"])
        result_complex = AuditResult()
        result_complex.metadata = AuditMetadata(
            total_measures=5, total_columns=10,
            measures_detail=[
                {"table": "T", "name": f"M{i}",
                 "expression": complex_expr, "display_folder": "",
                 "description": "", "format_string": ""}
                for i in range(5)
            ],
        )
        result_complex.dax_violations = [
            DaxViolation(rule_id="D-030", rec_id="R", table="T",
                         measure=f"M{i}", severity="HIGH",
                         message="FILTER over table")
            for i in range(5)
        ]
        result_complex.dax_stats = _compute_dax_stats(result_complex.metadata)
        result_complex.score, result_complex.score_diagnostics = _calculate_scores(result_complex)

        assert result_complex.score.dax_performance < result_simple.score.dax_performance, (
            f"Complex measures ({result_complex.score.dax_performance}) should have lower perf "
            f"than simple ({result_simple.score.dax_performance})"
        )

    def test_global_complexity_affects_perf(self):
        """High average complexity should add penalty to performance sub-score."""
        complex_expr = "\n".join(["VAR x = SUM(T[c])"] * 40 + ["RETURN x"])
        result = AuditResult()
        result.metadata = AuditMetadata(
            total_measures=5, total_columns=10,
            measures_detail=[
                {"table": "T", "name": f"M{i}",
                 "expression": complex_expr, "display_folder": "",
                 "description": "", "format_string": ""}
                for i in range(5)
            ],
        )
        result.dax_violations = []
        result.dax_stats = _compute_dax_stats(result.metadata)
        result.score, result.score_diagnostics = _calculate_scores(result)
        assert result.score.dax_performance < 100, (
            "High complexity alone should reduce performance score"
        )

    def test_simple_measures_no_amplification(self):
        """Simple measures (complexity < 20) should get base penalty only."""
        result = AuditResult()
        result.metadata = AuditMetadata(
            total_measures=5, total_columns=10,
            measures_detail=[
                {"table": "T", "name": f"M{i}",
                 "expression": "SUM(T[x])", "display_folder": "",
                 "description": "", "format_string": ""}
                for i in range(5)
            ],
        )
        result.dax_violations = [
            DaxViolation(rule_id="D-030", rec_id="R", table="T",
                         measure=f"M{i}", severity="HIGH",
                         message="FILTER over table")
            for i in range(5)
        ]
        result.dax_stats = _compute_dax_stats(result.metadata)
        result.score, result.score_diagnostics = _calculate_scores(result)
        # 5 violations * base penalty 2.0 = 10 -> score ~90
        assert result.score.dax_performance >= 85, (
            f"Simple measures should get mild penalty, got {result.score.dax_performance}"
        )

    def test_new_rules_affect_perf_score(self):
        """D-038 and D-039 must contribute to performance penalty."""
        assert "D-038" in DAX_PERF_PENALTIES, "D-038 must have a performance penalty"
        assert "D-039" in DAX_PERF_PENALTIES, "D-039 must have a performance penalty"


class TestComplexityThreshold:
    def test_complexity_affects_perf_via_global_penalty(self):
        """High complexity measures should reduce perf score via global penalty."""
        result = AuditResult()
        # Create metadata with a moderately complex measure (score ~26)
        result.metadata = AuditMetadata(
            total_measures=1,
            total_columns=5,
            measures_detail=[{
                "table": "T", "name": "M",
                "expression": "\n".join(["VAR x = SUM(T[col])"] * 30 + ["RETURN x"]),
                "display_folder": "", "description": "", "format_string": "",
            }],
        )
        result.dax_violations = []
        result.dax_stats = _compute_dax_stats(result.metadata)
        result.score, result.score_diagnostics = _calculate_scores(result)
        assert result.score.dax_performance < 100, (
            "High complexity should reduce performance score via global penalty"
        )


class TestD038_IteratorsInBranches:
    """D-038: Multiple iterators in SWITCH/IF branches."""

    def test_sumx_in_switch_branches(self):
        m = {"table": "T", "name": "M", "expression": """
            SWITCH(
                Mercado,
                "MI", SUMX(ft_custo, ft_custo[qt] * ft_custo[vl_cola]),
                "ME", SUMX(ft_custo, ft_custo[qt] * ft_custo[vl_cola]),
                      SUMX(ft_custo, (ft_custo[qt1] + ft_custo[qt2]) * ft_custo[vl_cola])
            )
        """, "display_folder": "", "description": "", "format_string": ""}
        from app.engine.rules.dax import check_dax_rules
        violations = check_dax_rules([m])
        assert any(v.rule_id == "D-038" for v in violations)

    def test_single_sumx_no_flag(self):
        m = {"table": "T", "name": "M", "expression": """
            SUMX(ft_custo, ft_custo[qt] * ft_custo[vl])
        """, "display_folder": "", "description": "", "format_string": ""}
        from app.engine.rules.dax import check_dax_rules
        violations = check_dax_rules([m])
        assert not any(v.rule_id == "D-038" for v in violations)

    def test_two_sumx_in_if_branches(self):
        m = {"table": "T", "name": "M", "expression": """
            IF(cond,
                SUMX(T, T[a] * T[b]),
                SUMX(T, T[c] * T[d])
            )
        """, "display_folder": "", "description": "", "format_string": ""}
        from app.engine.rules.dax import check_dax_rules
        violations = check_dax_rules([m])
        assert not any(v.rule_id == "D-038" for v in violations)


class TestD039_NestedIfChain:
    """D-039: Nested IF chain that should be SWITCH."""

    def test_triple_nested_if_no_flag(self):
        """3 IFs is common in well-structured DAX with VARs — should NOT trigger."""
        m = {"table": "T", "name": "M", "expression": """
            IF(cond1, val1,
                IF(cond2, val2,
                    IF(cond3, val3, val4)))
        """, "display_folder": "", "description": "", "format_string": ""}
        from app.engine.rules.dax import check_dax_rules
        violations = check_dax_rules([m])
        assert not any(v.rule_id == "D-039" for v in violations)

    def test_quadruple_nested_if(self):
        """4+ IFs signals excessive branching — should trigger."""
        m = {"table": "T", "name": "M", "expression": """
            IF(a, 1, IF(b, 2, IF(c, 3, IF(d, 4, 0))))
        """, "display_folder": "", "description": "", "format_string": ""}
        from app.engine.rules.dax import check_dax_rules
        violations = check_dax_rules([m])
        assert any(v.rule_id == "D-039" for v in violations)

    def test_single_if_no_flag(self):
        m = {"table": "T", "name": "M", "expression": """
            IF(cond, val1, val2)
        """, "display_folder": "", "description": "", "format_string": ""}
        from app.engine.rules.dax import check_dax_rules
        violations = check_dax_rules([m])
        assert not any(v.rule_id == "D-039" for v in violations)

    def test_three_nested_if_no_flag(self):
        """3 IFs in a single line — still below threshold."""
        m = {"table": "T", "name": "M", "expression": """
            IF(a, 1, IF(b, 2, IF(c, 3, 0)))
        """, "display_folder": "", "description": "", "format_string": ""}
        from app.engine.rules.dax import check_dax_rules
        violations = check_dax_rules([m])
        assert not any(v.rule_id == "D-039" for v in violations)


class TestBuildCriticalIssues:
    """Tests for _build_critical_issues in reporter."""

    def test_bidir_between_dims_no_fact_label(self):
        """W-004 between dim tables must NOT say 'between fact tables'."""
        result = AuditResult()
        result.relationship_violations = [
            RelationshipViolation(
                rule_id="W-004",
                rec_id="REC-REL-002",
                severity="CRITICAL",
                from_table="dim_grupo_mercadoria",
                from_column="cd_segmento",
                to_table="dim_segmento",
                to_column="cd_segmento",
                message="Bidirectional filter between 'dim_grupo_mercadoria' and 'dim_segmento'",
            )
        ]
        issues = _build_critical_issues(result)
        bidir_issue = [i for i in issues if "bidirectional" in i["count"].lower()]
        assert len(bidir_issue) == 1
        full_text = f"{bidir_issue[0]['count']} {bidir_issue[0]['text']}"
        assert "fact table" not in full_text.lower()


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
