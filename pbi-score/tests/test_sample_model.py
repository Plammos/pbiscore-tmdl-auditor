"""End-to-end audit of the synthetic sample model in tests/fixtures/sample_model."""
from pathlib import Path

import pytest

from app.engine.audit import run_audit
from app.reporter.html import render_report

SAMPLE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "sample_model" / "definition"


@pytest.fixture(scope="module")
def result():
    return run_audit(SAMPLE)


def test_metadata(result):
    m = result.metadata
    assert result.report_name == "SalesDemo"
    assert m.total_tables == 4
    assert m.total_relationships == 4
    assert m.total_measures == 12


def test_naming_flags_unprefixed_columns(result):
    flagged = {(v.table, v.column) for v in result.naming_violations}
    assert flagged == {
        ("Customer", "Country"), ("Product", "Color"),
        ("Sales", "Quantity"), ("Sales", "OrderFlag"),
    }


def test_dax_rules_fire_on_bad_measures(result):
    fired = {(v.rule_id, v.measure) for v in result.dax_violations}
    assert ("D-016", "Margin Unsafe") in fired          # division without DIVIDE
    assert ("D-005", "Sales 2021") in fired             # hardcoded year
    assert ("D-030", "Sales Filter Table") in fired     # FILTER on whole table
    assert ("D-031", "Sales Iterator") in fired         # unnecessary SUMX
    assert ("D-032", "Nested Iterators") in fired       # nested iterators
    assert ("D-035", "Sales Safe") in fired             # IFERROR
    assert ("D-020", "test_Sales Old") in fired         # obsolete name
    assert ("D-037", "test_Sales Old") in fired         # alias measure


def test_good_measures_are_clean(result):
    clean = {"Total Sales", "Total Cost", "Margin %", "Product Count", "Customer Count"}
    assert not {v.measure for v in result.dax_violations} & clean


def test_relationship_rules(result):
    ids = {v.rule_id for v in result.relationship_violations}
    assert ids == {"W-004", "W-006"}


def test_score_is_mid_range(result):
    assert 0 < result.score.overall < 90
    assert result.score.grade in {"B", "C", "D"}


def test_html_report_renders(result):
    html = render_report(result)
    assert "SalesDemo" in html
