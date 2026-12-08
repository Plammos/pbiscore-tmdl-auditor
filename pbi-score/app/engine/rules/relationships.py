"""
Relationship Rules — PBI Score Engine
Validates model relationships for best practices.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RelationshipViolation:
    rule_id: str
    rec_id: str
    severity: str
    from_table: str
    from_column: str
    to_table: str
    to_column: str
    message: str
    detail: str = ""


def _is_fact_table(table_name: str, relationships: list[dict] | None = None) -> bool:
    from app.engine.classify import classify_table, TableType
    return classify_table(table_name, relationships=relationships) == TableType.FACT


def _is_isolated_pair(from_table: str, to_table: str,
                      all_relationships: list[dict]) -> bool:
    """Check if both tables are disconnected from the rest of the model.

    A pair is 'isolated' when neither table participates in
    any OTHER relationship (only connected to each other).
    """
    pair = {from_table.lower().strip("'\""), to_table.lower().strip("'\"")}

    for rel in all_relationships:
        ft = rel["from_table"].lower().strip("'\"")
        tt = rel["to_table"].lower().strip("'\"")
        edge = {ft, tt}

        if edge == pair:
            continue

        if ft in pair or tt in pair:
            return False

    return True


def check_relationship_rules(relationships: list[dict]) -> list[RelationshipViolation]:
    """Validate relationships for anti-patterns.

    Args:
        relationships: list of dicts with keys:
            from_table, from_column, to_table, to_column,
            cross_filtering, to_cardinality, is_active

    Returns:
        list of RelationshipViolation objects
    """
    violations: list[RelationshipViolation] = []

    for rel in relationships:
        from_cardinality = (rel.get("from_cardinality") or "").strip().lower()
        to_cardinality = (rel.get("to_cardinality") or "").strip().lower()

        is_isolated = _is_isolated_pair(
            rel["from_table"], rel["to_table"], relationships
        )

        # W-003: Many-to-Many
        if to_cardinality == "many" and from_cardinality in ("", "many"):
            violations.append(
                RelationshipViolation(
                    rule_id="W-003",
                    rec_id="REC-REL-001",
                    severity="MEDIUM" if is_isolated else "CRITICAL",
                    from_table=rel["from_table"],
                    from_column=rel["from_column"],
                    to_table=rel["to_table"],
                    to_column=rel["to_column"],
                    message=f"Many-to-Many relationship between '{rel['from_table']}' and '{rel['to_table']}'",
                    detail=f"Create bridge table bridge_{rel['from_table']}_{rel['to_table']}",
                )
            )

        # W-004: Bidirectional cross-filtering
        if rel.get("cross_filtering") == "bothDirections":
            violations.append(
                RelationshipViolation(
                    rule_id="W-004",
                    rec_id="REC-REL-002",
                    severity="MEDIUM" if is_isolated else "CRITICAL",
                    from_table=rel["from_table"],
                    from_column=rel["from_column"],
                    to_table=rel["to_table"],
                    to_column=rel["to_column"],
                    message=f"Bidirectional filter between '{rel['from_table']}' and '{rel['to_table']}'",
                    detail="Remove crossFilteringBehavior: bothDirections. Use CROSSFILTER() in DAX",
                )
            )

        # W-005: Fact-to-Fact relationship (anti-pattern for star schema)
        if _is_fact_table(rel["from_table"], relationships) and _is_fact_table(rel["to_table"], relationships):
            violations.append(
                RelationshipViolation(
                    rule_id="W-005",
                    rec_id="REC-REL-003",
                    severity="MEDIUM" if is_isolated else "CRITICAL",
                    from_table=rel["from_table"],
                    from_column=rel["from_column"],
                    to_table=rel["to_table"],
                    to_column=rel["to_column"],
                    message=f"Fact-to-fact relationship between '{rel['from_table']}' and '{rel['to_table']}'",
                    detail="Interpose a dimension/bridge table to avoid direct fact-to-fact join.",
                )
            )

    return violations


def check_inactive_usage(
    relationships: list[dict], measures: list[dict]
) -> list[RelationshipViolation]:
    """W-006: Detect inactive relationships never activated by USERELATIONSHIP.

    Args:
        relationships: list of relationship dicts (same as check_relationship_rules)
        measures: list of measure dicts with 'expression' key

    Returns:
        list of RelationshipViolation for dead inactive relationships
    """
    import re

    violations: list[RelationshipViolation] = []
    all_dax = "\n".join(m.get("expression", "") for m in measures)

    for rel in relationships:
        if rel.get("is_active", True):
            continue

        from_t = rel["from_table"].strip("'\"")
        from_c = rel["from_column"].strip("'\"")
        to_t = rel["to_table"].strip("'\"")
        to_c = rel["to_column"].strip("'\"")

        pattern = re.compile(
            rf"USERELATIONSHIP\s*\(.*?{re.escape(from_c)}.*?{re.escape(to_c)}.*?\)"
            rf"|USERELATIONSHIP\s*\(.*?{re.escape(to_c)}.*?{re.escape(from_c)}.*?\)",
            re.IGNORECASE | re.DOTALL,
        )

        if not pattern.search(all_dax):
            violations.append(
                RelationshipViolation(
                    rule_id="W-006",
                    rec_id="REC-REL-004",
                    severity="MEDIUM",
                    from_table=rel["from_table"],
                    from_column=rel["from_column"],
                    to_table=rel["to_table"],
                    to_column=rel["to_column"],
                    message=f"Inactive relationship between '{from_t}' and '{to_t}' is never activated by USERELATIONSHIP",
                    detail="Remove this relationship or activate it if needed.",
                )
            )

    return violations
