"""
Metadata Extractor — PBI Score Engine
Extracts structured audit metadata from the parsed TmdlModel.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .parser import TmdlModel, parse_definition_folder


@dataclass
class AuditMetadata:
    report_name: str = ""
    total_tables: int = 0
    total_columns: int = 0
    total_measures: int = 0
    total_relationships: int = 0
    total_roles: int = 0
    has_rls: bool = False
    culture: str = ""
    tables_detail: list[dict] = field(default_factory=list)
    columns_detail: list[dict] = field(default_factory=list)
    measures_detail: list[dict] = field(default_factory=list)
    relationships_detail: list[dict] = field(default_factory=list)
    roles_detail: list[str] = field(default_factory=list)


def extract_metadata(model: TmdlModel) -> AuditMetadata:
    """Convert parsed TmdlModel into flat AuditMetadata for rules processing."""
    meta = AuditMetadata(
        culture=model.culture,
        total_tables=len(model.tables),
        total_relationships=len(model.relationships),
        total_roles=len(model.roles),
        has_rls=len(model.roles) > 0,
        roles_detail=list(model.roles) if model.roles else [],
    )

    for table in model.tables:
        meta.tables_detail.append({
            "name": table.name,
            "column_count": len(table.columns),
            "measure_count": len(table.measures),
            "has_partition": table.has_partition,
            "partition_mode": table.partition_mode,
        })

        for col in table.columns:
            meta.total_columns += 1
            meta.columns_detail.append({
                "table": table.name,
                "name": col.name,
                "data_type": col.data_type,
                "source_column": col.source_column,
                "is_calculated": col.is_calculated,
            })

        for m in table.measures:
            meta.total_measures += 1
            meta.measures_detail.append({
                "table": table.name,
                "name": m.name,
                "expression": m.expression,
                "display_folder": m.display_folder,
                "description": m.description,
                "format_string": m.format_string,
            })

    for rel in model.relationships:
        meta.relationships_detail.append({
            "id": rel.id,
            "from_table": rel.from_table,
            "from_column": rel.from_column,
            "to_table": rel.to_table,
            "to_column": rel.to_column,
            "from_cardinality": rel.from_cardinality,
            "cross_filtering": rel.cross_filtering,
            "to_cardinality": rel.to_cardinality,
            "is_active": rel.is_active,
        })

    return meta


def _resolve_model_name(definition_path: Path) -> str:
    """Extract a human-friendly model name from the TMDL structure.

    Priority: model.tmdl first line → .SemanticModel ancestor folder → parent dir.
    """
    import re

    # 1) Parse model name from model.tmdl (first line: "model 'Name'" or "model Name")
    model_file = definition_path / "model.tmdl"
    if model_file.exists():
        try:
            first_line = model_file.read_text(encoding="utf-8-sig").split("\n", 1)[0].strip()
            m = re.match(r"model\s+(.+)", first_line)
            if m:
                name = m.group(1).strip().strip("'")
                if name and name.lower() != "model":
                    return name
        except Exception:
            pass

    # 2) Look for .SemanticModel folder in ancestors
    for parent in [definition_path] + list(definition_path.parents):
        if parent.name.endswith(".SemanticModel"):
            return parent.name.replace(".SemanticModel", "")
        if parent.name.startswith("pbiscore_") or parent == parent.parent:
            break

    # 3) Fallback: parent folder, cleaned of temp prefixes
    raw = definition_path.parent.name.replace(".SemanticModel", "")
    if raw.startswith("pbiscore_"):
        return "Power BI Model"
    return raw


def extract_from_path(definition_path: str | Path) -> AuditMetadata:
    """Convenience: parse + extract in one call."""
    path = Path(definition_path)
    model = parse_definition_folder(path)
    meta = extract_metadata(model)
    meta.report_name = _resolve_model_name(path)
    return meta
