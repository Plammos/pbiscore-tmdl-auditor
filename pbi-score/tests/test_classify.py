"""Tests for unified table classification."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from app.engine.classify import classify_table, TableType


class TestClassifyByName:
    """Naming-convention classification."""

    @pytest.mark.parametrize("name,expected", [
        ("dim_calendario", TableType.DIM),
        ("dim_material", TableType.DIM),
        ("tb_dim_cliente", TableType.DIM),
        ("vw_dim_produto", TableType.DIM),
        ("d_mercado", TableType.DIM),
        ("ft_expedicao", TableType.FACT),
        ("ft_custo", TableType.FACT),
        ("tb_ft_vendas", TableType.FACT),
        ("vw_ft_vendas", TableType.FACT),
        ("fact_sales", TableType.FACT),
        ("fato_vendas", TableType.FACT),
        ("iMedidas", TableType.OTHER),
        ("P_colunas_evolucao", TableType.OTHER),
        ("bridge_material_grupo", TableType.OTHER),
    ])
    def test_name_classification(self, name, expected):
        result = classify_table(name)
        assert result == expected, f"{name} should be {expected}, got {result}"

    def test_ambiguous_name_without_topology(self):
        """A name like 'financeiro' starts with 'f' but is not necessarily fact."""
        result = classify_table("financeiro_lookup")
        assert result == TableType.OTHER


class TestClassifyByTopology:
    """Topology-enhanced classification using relationship cardinality."""

    def test_many_side_is_fact(self):
        """Table consistently on 'many' side of 1:N relationships -> FACT."""
        relationships = [
            {"from_table": "vendas", "to_table": "dim_produto",
             "from_cardinality": "many", "to_cardinality": "one"},
            {"from_table": "vendas", "to_table": "dim_calendario",
             "from_cardinality": "many", "to_cardinality": "one"},
        ]
        result = classify_table("vendas", relationships=relationships)
        assert result == TableType.FACT

    def test_one_side_is_dim(self):
        """Table consistently on 'one' side of 1:N relationships -> DIM."""
        relationships = [
            {"from_table": "ft_vendas", "to_table": "calendario",
             "from_cardinality": "many", "to_cardinality": "one"},
            {"from_table": "ft_custo", "to_table": "calendario",
             "from_cardinality": "many", "to_cardinality": "one"},
        ]
        result = classify_table("calendario", relationships=relationships)
        assert result == TableType.DIM

    def test_no_relationships_falls_back_to_name(self):
        """Tables with no relationships classified by name only."""
        result = classify_table("dim_calendario", relationships=[])
        assert result == TableType.DIM

    def test_naming_takes_precedence_for_clear_prefixes(self):
        """Strong naming prefixes (dim_, ft_) always win over topology."""
        relationships = [
            {"from_table": "dim_special", "to_table": "other",
             "from_cardinality": "many", "to_cardinality": "one"},
        ]
        result = classify_table("dim_special", relationships=relationships)
        assert result == TableType.DIM

    def test_parameter_table(self):
        """Tables with no relationships and starting with P_ are OTHER."""
        result = classify_table("P_colunas_evolucao", relationships=[])
        assert result == TableType.OTHER
