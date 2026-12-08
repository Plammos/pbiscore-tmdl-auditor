"""
TMDL Parser — PBI Score Engine
Parses .tmdl files using tab-indentation state machine.
Handles: tables, columns, measures (incl. multi-line DAX), relationships.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TmdlColumn:
    name: str
    table: str
    data_type: str = ""
    source_column: str = ""
    format_string: str = ""
    summarize_by: str = ""
    sort_by_column: str = ""
    lineage_tag: str = ""
    is_calculated: bool = False
    expression: str = ""


@dataclass
class TmdlMeasure:
    name: str
    table: str
    expression: str = ""
    format_string: str = ""
    display_folder: str = ""
    description: str = ""
    lineage_tag: str = ""


@dataclass
class TmdlRelationship:
    id: str = ""
    from_table: str = ""
    from_column: str = ""
    to_table: str = ""
    to_column: str = ""
    from_cardinality: str = "many"
    cross_filtering: str = "oneDirection"
    to_cardinality: str = "one"
    is_active: bool = True


@dataclass
class TmdlTable:
    name: str
    lineage_tag: str = ""
    columns: list[TmdlColumn] = field(default_factory=list)
    measures: list[TmdlMeasure] = field(default_factory=list)
    has_partition: bool = False
    partition_mode: str = ""


@dataclass
class TmdlModel:
    tables: list[TmdlTable] = field(default_factory=list)
    relationships: list[TmdlRelationship] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    culture: str = ""
    source_path: str = ""


def _strip_quotes(name: str) -> str:
    """Remove surrounding single quotes from TMDL identifiers."""
    if name.startswith("'") and name.endswith("'"):
        return name[1:-1]
    return name


def _parse_column_ref(ref: str) -> tuple[str, str]:
    """Parse 'Table'.'Column' or Table.Column into (table, column)."""
    ref = ref.strip()
    # Handle quoted format: 'Table'.'Column'
    if ref.startswith("'"):
        end_quote = ref.find("'", 1)
        if end_quote > 0 and end_quote + 1 < len(ref) and ref[end_quote + 1] == ".":
            table_part = ref[1:end_quote]
            col_part = ref[end_quote + 2:]
            return table_part, _strip_quotes(col_part)
    # Handle unquoted format: Table.Column
    dot_pos = ref.find(".")
    if dot_pos > 0:
        return _strip_quotes(ref[:dot_pos].strip()), _strip_quotes(ref[dot_pos + 1:].strip())
    return "", _strip_quotes(ref)


def _indent_level(line: str) -> int:
    """Count leading tabs."""
    return len(line) - len(line.lstrip("\t"))


def parse_table_file(file_path: Path) -> TmdlTable:
    """Parse a single table .tmdl file and return a TmdlTable."""
    text = file_path.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    if not lines:
        return TmdlTable(name=file_path.stem)

    table_name = file_path.stem
    first_line = lines[0].strip()
    match = re.match(r"table\s+(.+)", first_line)
    if match:
        table_name = _strip_quotes(match.group(1).strip())

    table = TmdlTable(name=table_name)
    i = 1
    # Track TMDL /// doc comments to attach as descriptions
    pending_doc_comment: list[str] = []
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            pending_doc_comment.clear()
            i += 1
            continue

        # Accumulate /// doc comments (TMDL description format)
        if stripped.startswith("///"):
            pending_doc_comment.append(stripped[3:].strip())
            i += 1
            continue

        indent = _indent_level(line)

        if stripped.startswith("lineageTag:") and indent == 1:
            table.lineage_tag = stripped.split(":", 1)[1].strip()
            i += 1
            continue

        # ── Calculated column FIRST: column Name = <expression> ──
        if stripped.startswith("column ") and indent == 1 and "=" in stripped:
            pending_doc_comment.clear()
            parts = stripped[7:].split("=", 1)
            col_name = _strip_quotes(parts[0].strip())
            inline_expr = parts[1].strip() if len(parts) > 1 else ""
            col = TmdlColumn(name=col_name, table=table_name, is_calculated=True)

            # Collect expression (may span backtick block)
            calc_dax_lines: list[str] = []
            in_backtick_block = False
            if inline_expr.startswith("```"):
                in_backtick_block = True
                rest = inline_expr[3:]
                if rest:
                    calc_dax_lines.append(rest)
            elif inline_expr:
                calc_dax_lines.append(inline_expr)

            i += 1
            while i < len(lines):
                cline = lines[i]
                cstripped = cline.strip()
                cindent = _indent_level(cline)

                if in_backtick_block:
                    if cstripped == "```":
                        in_backtick_block = False
                        i += 1
                        continue
                    calc_dax_lines.append(cstripped)
                    i += 1
                    continue

                if not cstripped:
                    i += 1
                    continue
                if cindent <= 1:
                    break
                if cstripped.startswith("dataType:"):
                    col.data_type = cstripped.split(":", 1)[1].strip()
                elif cstripped.startswith("lineageTag:"):
                    col.lineage_tag = cstripped.split(":", 1)[1].strip()
                elif cstripped.startswith("formatString:"):
                    col.format_string = cstripped.split(":", 1)[1].strip()
                elif cstripped.startswith("summarizeBy:"):
                    col.summarize_by = cstripped.split(":", 1)[1].strip()
                elif cstripped.startswith("sortByColumn:"):
                    col.sort_by_column = _strip_quotes(cstripped.split(":", 1)[1].strip())
                i += 1

            col.expression = "\n".join(calc_dax_lines).strip()
            table.columns.append(col)
            continue

        # ── Regular column (no '=') ──
        if stripped.startswith("column ") and indent == 1:
            pending_doc_comment.clear()
            col_name = _strip_quotes(stripped[7:].strip())
            col = TmdlColumn(name=col_name, table=table_name)
            i += 1
            while i < len(lines):
                cline = lines[i]
                cstripped = cline.strip()
                cindent = _indent_level(cline)
                if not cstripped:
                    i += 1
                    continue
                if cindent <= 1:
                    break
                if cstripped.startswith("dataType:"):
                    col.data_type = cstripped.split(":", 1)[1].strip()
                elif cstripped.startswith("sourceColumn:"):
                    col.source_column = cstripped.split(":", 1)[1].strip()
                elif cstripped.startswith("formatString:"):
                    col.format_string = cstripped.split(":", 1)[1].strip()
                elif cstripped.startswith("summarizeBy:"):
                    col.summarize_by = cstripped.split(":", 1)[1].strip()
                elif cstripped.startswith("sortByColumn:"):
                    col.sort_by_column = _strip_quotes(cstripped.split(":", 1)[1].strip())
                elif cstripped.startswith("lineageTag:"):
                    col.lineage_tag = cstripped.split(":", 1)[1].strip()
                i += 1
            table.columns.append(col)
            continue

        if stripped.startswith("measure ") and indent == 1:
            measure_match = re.match(r"measure\s+(.+?)(?:\s*=\s*(.*))?$", stripped)
            if not measure_match:
                i += 1
                continue

            m_name = _strip_quotes(measure_match.group(1).strip())
            inline_expr = measure_match.group(2) or ""
            measure = TmdlMeasure(name=m_name, table=table_name)

            # Apply /// doc comment as description
            if pending_doc_comment:
                measure.description = " ".join(pending_doc_comment)
                pending_doc_comment.clear()

            dax_lines: list[str] = []
            in_backtick_block = False

            if inline_expr.strip().startswith("```"):
                in_backtick_block = True
                rest = inline_expr.strip()[3:]
                if rest:
                    dax_lines.append(rest)
            elif inline_expr.strip():
                dax_lines.append(inline_expr.strip())

            i += 1
            while i < len(lines):
                mline = lines[i]
                mstripped = mline.strip()
                mindent = _indent_level(mline)

                if in_backtick_block:
                    if mstripped == "```":
                        in_backtick_block = False
                        i += 1
                        continue
                    dax_lines.append(mstripped)
                    i += 1
                    continue

                if not mstripped:
                    i += 1
                    continue

                if mindent <= 1:
                    break

                if mindent >= 3 and not any(
                    mstripped.startswith(kw)
                    for kw in [
                        "formatString:",
                        "displayFolder:",
                        "lineageTag:",
                        "description:",
                        "annotation ",
                        "changedProperty",
                    ]
                ):
                    dax_lines.append(mstripped)
                    i += 1
                    continue

                if mindent == 2:
                    if mstripped.startswith("formatString:"):
                        measure.format_string = mstripped.split(":", 1)[1].strip()
                    elif mstripped.startswith("displayFolder:"):
                        measure.display_folder = mstripped.split(":", 1)[1].strip()
                    elif mstripped.startswith("lineageTag:"):
                        measure.lineage_tag = mstripped.split(":", 1)[1].strip()
                    elif mstripped.startswith("description:"):
                        measure.description = mstripped.split(":", 1)[1].strip()
                i += 1

            measure.expression = "\n".join(dax_lines).strip()
            table.measures.append(measure)
            continue

        if stripped.startswith("partition ") and indent == 1:
            table.has_partition = True
            i += 1
            while i < len(lines):
                pline = lines[i]
                pstripped = pline.strip()
                if pstripped.startswith("mode:"):
                    table.partition_mode = pstripped.split(":", 1)[1].strip()
                if not pstripped or _indent_level(pline) <= 1:
                    if not pstripped:
                        i += 1
                        continue
                    break
                i += 1
            continue

        i += 1

    return table


def parse_relationships_file(file_path: Path) -> list[TmdlRelationship]:
    """Parse relationships.tmdl into a list of TmdlRelationship."""
    text = file_path.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    relationships: list[TmdlRelationship] = []
    i = 0

    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("relationship "):
            rel_id = stripped.split(" ", 1)[1].strip()
            rel = TmdlRelationship(id=rel_id)
            i += 1
            while i < len(lines):
                rline = lines[i].strip()
                if not rline:
                    i += 1
                    continue
                if _indent_level(lines[i]) == 0:
                    break
                if rline.startswith("fromColumn:"):
                    t, c = _parse_column_ref(rline.split(":", 1)[1].strip())
                    rel.from_table = t
                    rel.from_column = c
                elif rline.startswith("toColumn:"):
                    t, c = _parse_column_ref(rline.split(":", 1)[1].strip())
                    rel.to_table = t
                    rel.to_column = c
                elif rline.startswith("fromCardinality:"):
                    rel.from_cardinality = rline.split(":", 1)[1].strip()
                elif rline.startswith("crossFilteringBehavior:"):
                    rel.cross_filtering = rline.split(":", 1)[1].strip()
                elif rline.startswith("toCardinality:"):
                    rel.to_cardinality = rline.split(":", 1)[1].strip()
                elif rline.startswith("isActive:"):
                    rel.is_active = rline.split(":", 1)[1].strip().lower() != "false"
                i += 1
            relationships.append(rel)
            continue
        i += 1

    return relationships


def parse_model_file(file_path: Path) -> dict:
    """Parse model.tmdl for culture, roles, and table references."""
    text = file_path.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    info: dict = {"culture": "", "roles": [], "table_refs": []}

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("culture:"):
            info["culture"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("ref table "):
            info["table_refs"].append(_strip_quotes(stripped[10:].strip()))
        elif stripped.startswith("ref role "):
            info["roles"].append(_strip_quotes(stripped[9:].strip()))

    return info


def parse_definition_folder(definition_path: Path) -> TmdlModel:
    """Parse an entire .SemanticModel/definition folder into a TmdlModel."""
    model = TmdlModel(source_path=str(definition_path))

    model_file = definition_path / "model.tmdl"
    if model_file.exists():
        info = parse_model_file(model_file)
        model.culture = info["culture"]
        model.roles = info["roles"]

    rel_file = definition_path / "relationships.tmdl"
    if rel_file.exists():
        model.relationships = parse_relationships_file(rel_file)

    tables_dir = definition_path / "tables"
    if tables_dir.exists():
        for tmdl_file in sorted(tables_dir.glob("*.tmdl")):
            table = parse_table_file(tmdl_file)
            model.tables.append(table)

    return model
