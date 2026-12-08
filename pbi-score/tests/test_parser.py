"""
Unit tests for the TMDL Parser — PBI Score Engine
Covers: parse_table_file, parse_relationships_file, parse_model_file,
        parse_definition_folder, helper functions (_strip_quotes, _parse_column_ref, _indent_level).
"""
from __future__ import annotations

from pathlib import Path

from app.engine.parser import (
    TmdlModel,
    _indent_level,
    _parse_column_ref,
    _strip_quotes,
    parse_definition_folder,
    parse_model_file,
    parse_relationships_file,
    parse_table_file,
)


# ══════════════════════════════════════════════════════════════════════
# Helper utilities
# ══════════════════════════════════════════════════════════════════════

class TestStripQuotes:
    def test_quoted_name(self):
        assert _strip_quotes("'Sales'") == "Sales"

    def test_unquoted_name(self):
        assert _strip_quotes("Sales") == "Sales"

    def test_empty_string(self):
        assert _strip_quotes("") == ""

    def test_single_quote_only(self):
        # Single quote both starts and ends with "'" so it gets stripped
        assert _strip_quotes("'") == ""

    def test_mismatched_quotes(self):
        assert _strip_quotes("'Sales") == "'Sales"

    def test_name_with_spaces(self):
        assert _strip_quotes("'Date Table'") == "Date Table"


class TestParseColumnRef:
    def test_quoted_format(self):
        table, col = _parse_column_ref("'Sales'.'cd_SalesId'")
        assert table == "Sales"
        assert col == "cd_SalesId"

    def test_unquoted_format(self):
        table, col = _parse_column_ref("Sales.cd_SalesId")
        assert table == "Sales"
        assert col == "cd_SalesId"

    def test_no_dot(self):
        table, col = _parse_column_ref("cd_SalesId")
        assert table == ""
        assert col == "cd_SalesId"

    def test_spaces_around(self):
        table, col = _parse_column_ref("  Sales . cd_SalesId  ")
        assert table == "Sales"
        assert col == "cd_SalesId"

    def test_quoted_with_spaces_in_names(self):
        table, col = _parse_column_ref("'Date Table'.'Date Key'")
        assert table == "Date Table"
        assert col == "Date Key"


class TestIndentLevel:
    def test_no_indent(self):
        assert _indent_level("hello") == 0

    def test_one_tab(self):
        assert _indent_level("\thello") == 1

    def test_two_tabs(self):
        assert _indent_level("\t\thello") == 2

    def test_spaces_not_counted(self):
        assert _indent_level("    hello") == 0

    def test_empty_line(self):
        assert _indent_level("") == 0


# ══════════════════════════════════════════════════════════════════════
# parse_table_file
# ══════════════════════════════════════════════════════════════════════

class TestParseTableFile:
    def _write_tmdl(self, tmp: Path, name: str, content: str) -> Path:
        f = tmp / name
        f.write_text(content, encoding="utf-8")
        return f

    def test_empty_file(self, tmp_path):
        f = self._write_tmdl(tmp_path, "Empty.tmdl", "")
        table = parse_table_file(f)
        assert table.name == "Empty"
        assert table.columns == []
        assert table.measures == []

    def test_basic_table_name_parsed(self, tmp_path):
        content = "table Sales\n\tlineageTag: abc-123\n"
        f = self._write_tmdl(tmp_path, "Sales.tmdl", content)
        table = parse_table_file(f)
        assert table.name == "Sales"
        assert table.lineage_tag == "abc-123"

    def test_quoted_table_name(self, tmp_path):
        content = "table 'Date Table'\n\tlineageTag: dt-001\n"
        f = self._write_tmdl(tmp_path, "Date Table.tmdl", content)
        table = parse_table_file(f)
        assert table.name == "Date Table"

    def test_regular_column(self, tmp_path):
        content = (
            "table Sales\n"
            "\tcolumn cd_SalesId\n"
            "\t\tdataType: int64\n"
            "\t\tsourceColumn: cd_SalesId\n"
            "\t\tformatString: 0\n"
            "\t\tsummarizeBy: none\n"
            "\t\tlineageTag: col-001\n"
        )
        f = self._write_tmdl(tmp_path, "Sales.tmdl", content)
        table = parse_table_file(f)
        assert len(table.columns) == 1
        col = table.columns[0]
        assert col.name == "cd_SalesId"
        assert col.table == "Sales"
        assert col.data_type == "int64"
        assert col.source_column == "cd_SalesId"
        assert col.is_calculated is False
        assert col.lineage_tag == "col-001"

    def test_calculated_column_inline(self, tmp_path):
        content = (
            "table Sales\n"
            "\tcolumn Year = YEAR([Date])\n"
            "\t\tdataType: int64\n"
        )
        f = self._write_tmdl(tmp_path, "Sales.tmdl", content)
        table = parse_table_file(f)
        assert len(table.columns) == 1
        col = table.columns[0]
        assert col.name == "Year"
        assert col.is_calculated is True
        assert "YEAR" in col.expression

    def test_calculated_column_backtick_block(self, tmp_path):
        content = (
            "table Sales\n"
            "\tcolumn Profit = ```\n"
            "\t\t\t[Revenue] - [Cost]\n"
            "\t\t```\n"
            "\t\tdataType: double\n"
        )
        f = self._write_tmdl(tmp_path, "Sales.tmdl", content)
        table = parse_table_file(f)
        col = table.columns[0]
        assert col.is_calculated is True
        assert "Revenue" in col.expression
        assert "Cost" in col.expression

    def test_measure_inline(self, tmp_path):
        content = (
            "table Sales\n"
            "\tmeasure TotalSales = SUM(Sales[Amount])\n"
            "\t\tformatString: #,0.00\n"
            "\t\tdisplayFolder: Metrics\n"
            "\t\tdescription: Total sales amount\n"
            "\t\tlineageTag: m-001\n"
        )
        f = self._write_tmdl(tmp_path, "Sales.tmdl", content)
        table = parse_table_file(f)
        assert len(table.measures) == 1
        m = table.measures[0]
        assert m.name == "TotalSales"
        assert m.table == "Sales"
        assert "SUM" in m.expression
        assert m.format_string == "#,0.00"
        assert m.display_folder == "Metrics"
        assert m.description == "Total sales amount"

    def test_measure_multiline_backtick(self, tmp_path):
        content = (
            "table Sales\n"
            "\tmeasure AvgSales = ```\n"
            "\t\t\tDIVIDE(\n"
            "\t\t\t\tSUM(Sales[Amount]),\n"
            "\t\t\t\tCOUNTROWS(Sales)\n"
            "\t\t\t)\n"
            "\t\t```\n"
            "\t\tformatString: #,0.00\n"
        )
        f = self._write_tmdl(tmp_path, "Sales.tmdl", content)
        table = parse_table_file(f)
        assert len(table.measures) == 1
        m = table.measures[0]
        assert "DIVIDE" in m.expression
        assert "COUNTROWS" in m.expression

    def test_partition_detected(self, tmp_path):
        content = (
            "table Sales\n"
            "\tpartition Sales = m\n"
            "\t\tmode: import\n"
            "\t\tsource =\n"
            "\t\t\tlet Source = 1 in Source\n"
        )
        f = self._write_tmdl(tmp_path, "Sales.tmdl", content)
        table = parse_table_file(f)
        assert table.has_partition is True
        assert table.partition_mode == "import"

    def test_multiple_columns_and_measures(self, tmp_path):
        content = (
            "table Sales\n"
            "\tcolumn cd_Id\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tcolumn nm_Name\n"
            "\t\tdataType: string\n"
            "\n"
            "\tmeasure Total = SUM(Sales[Amount])\n"
            "\n"
            "\tmeasure Count = COUNTROWS(Sales)\n"
        )
        f = self._write_tmdl(tmp_path, "Sales.tmdl", content)
        table = parse_table_file(f)
        assert len(table.columns) == 2
        assert len(table.measures) == 2

    def test_utf8_bom_handled(self, tmp_path):
        content = "\ufefftable Sales\n\tlineageTag: bom-test\n"
        f = tmp_path / "Sales.tmdl"
        f.write_text(content, encoding="utf-8-sig")
        table = parse_table_file(f)
        assert table.name == "Sales"

    def test_column_sort_by(self, tmp_path):
        content = (
            "table Calendar\n"
            "\tcolumn MonthName\n"
            "\t\tdataType: string\n"
            "\t\tsortByColumn: 'MonthNumber'\n"
        )
        f = self._write_tmdl(tmp_path, "Calendar.tmdl", content)
        table = parse_table_file(f)
        assert table.columns[0].sort_by_column == "MonthNumber"


# ══════════════════════════════════════════════════════════════════════
# parse_relationships_file
# ══════════════════════════════════════════════════════════════════════

class TestParseRelationshipsFile:
    def test_basic_relationship(self, tmp_path):
        content = (
            "relationship rel-001\n"
            "\tfromColumn: 'Sales'.'cd_ProductId'\n"
            "\ttoColumn: 'Products'.'cd_ProductId'\n"
        )
        f = tmp_path / "relationships.tmdl"
        f.write_text(content, encoding="utf-8")
        rels = parse_relationships_file(f)
        assert len(rels) == 1
        r = rels[0]
        assert r.id == "rel-001"
        assert r.from_table == "Sales"
        assert r.from_column == "cd_ProductId"
        assert r.to_table == "Products"
        assert r.to_column == "cd_ProductId"

    def test_many_to_many(self, tmp_path):
        content = (
            "relationship rel-002\n"
            "\tfromColumn: 'A'.'key'\n"
            "\ttoColumn: 'B'.'key'\n"
            "\tfromCardinality: many\n"
            "\ttoCardinality: many\n"
        )
        f = tmp_path / "relationships.tmdl"
        f.write_text(content, encoding="utf-8")
        rels = parse_relationships_file(f)
        assert rels[0].from_cardinality == "many"
        assert rels[0].to_cardinality == "many"

    def test_bidirectional(self, tmp_path):
        content = (
            "relationship rel-003\n"
            "\tfromColumn: 'A'.'key'\n"
            "\ttoColumn: 'B'.'key'\n"
            "\tcrossFilteringBehavior: bothDirections\n"
        )
        f = tmp_path / "relationships.tmdl"
        f.write_text(content, encoding="utf-8")
        rels = parse_relationships_file(f)
        assert len(rels) == 1
        assert rels[0].cross_filtering == "bothDirections"

    def test_inactive_relationship(self, tmp_path):
        content = (
            "relationship rel-004\n"
            "\tfromColumn: 'A'.'key'\n"
            "\ttoColumn: 'B'.'key'\n"
            "\tisActive: false\n"
        )
        f = tmp_path / "relationships.tmdl"
        f.write_text(content, encoding="utf-8")
        rels = parse_relationships_file(f)
        assert rels[0].is_active is False

    def test_multiple_relationships(self, tmp_path):
        content = (
            "relationship rel-001\n"
            "\tfromColumn: 'A'.'k1'\n"
            "\ttoColumn: 'B'.'k1'\n"
            "\n"
            "relationship rel-002\n"
            "\tfromColumn: 'C'.'k2'\n"
            "\ttoColumn: 'D'.'k2'\n"
        )
        f = tmp_path / "relationships.tmdl"
        f.write_text(content, encoding="utf-8")
        rels = parse_relationships_file(f)
        assert len(rels) == 2

    def test_empty_file(self, tmp_path):
        f = tmp_path / "relationships.tmdl"
        f.write_text("", encoding="utf-8")
        rels = parse_relationships_file(f)
        assert rels == []


# ══════════════════════════════════════════════════════════════════════
# parse_model_file
# ══════════════════════════════════════════════════════════════════════

class TestParseModelFile:
    def test_basic_model(self, tmp_path):
        content = (
            "model Model\n"
            "\tculture: pt-BR\n"
            "\tref table Sales\n"
            "\tref table Products\n"
            "\tref role Admin\n"
        )
        f = tmp_path / "model.tmdl"
        f.write_text(content, encoding="utf-8")
        info = parse_model_file(f)
        assert info["culture"] == "pt-BR"
        assert info["table_refs"] == ["Sales", "Products"]
        assert info["roles"] == ["Admin"]

    def test_no_roles(self, tmp_path):
        content = "model Model\n\tculture: en-US\n"
        f = tmp_path / "model.tmdl"
        f.write_text(content, encoding="utf-8")
        info = parse_model_file(f)
        assert info["roles"] == []

    def test_quoted_refs(self, tmp_path):
        content = (
            "model Model\n"
            "\tref table 'Date Table'\n"
            "\tref role 'Power User'\n"
        )
        f = tmp_path / "model.tmdl"
        f.write_text(content, encoding="utf-8")
        info = parse_model_file(f)
        assert "Date Table" in info["table_refs"]
        assert "Power User" in info["roles"]


# ══════════════════════════════════════════════════════════════════════
# parse_definition_folder (integration)
# ══════════════════════════════════════════════════════════════════════

class TestParseDefinitionFolder:
    def _setup_model(self, tmp_path):
        """Create a minimal valid definition folder."""
        defn = tmp_path / "definition"
        defn.mkdir()
        tables_dir = defn / "tables"
        tables_dir.mkdir()

        (defn / "model.tmdl").write_text(
            "model TestModel\n\tculture: pt-BR\n\tref table Sales\n\tref role Viewer\n",
            encoding="utf-8",
        )
        (defn / "relationships.tmdl").write_text(
            "relationship rel-001\n\tfromColumn: 'Sales'.'cd_ProductId'\n\ttoColumn: 'Products'.'cd_ProductId'\n",
            encoding="utf-8",
        )
        (tables_dir / "Sales.tmdl").write_text(
            "table Sales\n\tcolumn cd_SalesId\n\t\tdataType: int64\n\n\tmeasure Total = SUM(Sales[Amount])\n",
            encoding="utf-8",
        )
        return defn

    def test_full_parse(self, tmp_path):
        defn = self._setup_model(tmp_path)
        model = parse_definition_folder(defn)
        assert isinstance(model, TmdlModel)
        assert model.culture == "pt-BR"
        assert len(model.tables) == 1
        assert model.tables[0].name == "Sales"
        assert len(model.tables[0].columns) == 1
        assert len(model.tables[0].measures) == 1
        assert len(model.relationships) == 1
        assert model.roles == ["Viewer"]

    def test_no_model_file(self, tmp_path):
        defn = tmp_path / "definition"
        defn.mkdir()
        tables_dir = defn / "tables"
        tables_dir.mkdir()
        (tables_dir / "T.tmdl").write_text("table T\n", encoding="utf-8")
        model = parse_definition_folder(defn)
        assert model.culture == ""
        assert len(model.tables) == 1

    def test_no_relationships_file(self, tmp_path):
        defn = tmp_path / "definition"
        defn.mkdir()
        model = parse_definition_folder(defn)
        assert model.relationships == []

    def test_no_tables_dir(self, tmp_path):
        defn = tmp_path / "definition"
        defn.mkdir()
        (defn / "model.tmdl").write_text("model M\n\tculture: en-US\n", encoding="utf-8")
        model = parse_definition_folder(defn)
        assert model.tables == []
        assert model.culture == "en-US"

    def test_source_path_set(self, tmp_path):
        defn = tmp_path / "definition"
        defn.mkdir()
        model = parse_definition_folder(defn)
        assert model.source_path == str(defn)
