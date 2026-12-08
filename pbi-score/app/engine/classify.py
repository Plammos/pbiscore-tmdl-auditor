"""Unified table classification — name conventions + relationship topology."""
from __future__ import annotations

from enum import Enum


class TableType(str, Enum):
    FACT = "fact"
    DIM = "dim"
    OTHER = "other"


# ── Strong prefixes: definitive classification ──
_DIM_PREFIXES = ("tb_dim", "vw_dim", "dim_", "dim", "d_")
_FACT_PREFIXES = ("tb_ft", "vw_ft", "ft_", "fact_", "fact", "fato_", "fato", "f_")


def classify_table(
    name: str,
    relationships: list[dict] | None = None,
) -> TableType:
    """Classify a table as FACT, DIM or OTHER.

    Strategy (in priority order):
    1. Strong naming prefixes (dim_, ft_, etc.) → definitive
    2. Relationship topology — if table is consistently on the "many"
       side of 1:N relationships → FACT; consistently "one" side → DIM
    3. Fallback → OTHER
    """
    lower = name.lower().strip("'\"")

    # ── 1. Strong naming prefixes ──
    if lower.startswith(_DIM_PREFIXES):
        return TableType.DIM
    if lower.startswith(_FACT_PREFIXES):
        return TableType.FACT

    # ── 2. Relationship topology ──
    if relationships:
        many_count = 0
        one_count = 0
        for rel in relationships:
            ft = rel["from_table"].lower().strip("'\"")
            tt = rel["to_table"].lower().strip("'\"")
            from_card = (rel.get("from_cardinality") or "").strip().lower()
            to_card = (rel.get("to_cardinality") or "").strip().lower()

            if ft == lower:
                if from_card == "many":
                    many_count += 1
                elif from_card == "one" or (from_card == "" and to_card == "many"):
                    one_count += 1
            if tt == lower:
                if to_card == "many":
                    many_count += 1
                elif to_card == "one" or (to_card == "" and from_card == "many"):
                    one_count += 1

        if many_count > 0 and one_count == 0:
            return TableType.FACT
        if one_count > 0 and many_count == 0:
            return TableType.DIM

    # ── 3. Fallback ──
    return TableType.OTHER
