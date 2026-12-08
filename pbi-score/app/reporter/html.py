"""
HTML Report Generator — PBI Score Engine
Renders AuditResult into a standalone HTML cockpit using Jinja2.
"""
from __future__ import annotations

import html as _html
import json
import re
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, BaseLoader

from app import __version__
from app.engine.audit import AuditResult


def _score_color(score: float) -> str:
    if score >= 75:
        return "#10b981"
    elif score >= 40:
        return "#f59e0b"
    return "#ef4444"


def _score_class(score: float) -> str:
    if score >= 75:
        return "text-success"
    elif score >= 40:
        return "text-warning"
    return "text-danger"


def _classify_table(name: str) -> str:
    from app.engine.classify import classify_table
    return classify_table(name).value


def _generate_mermaid(result: AuditResult) -> str:
    if not result.metadata or not result.metadata.relationships_detail:
        return ""

    violated = {}
    violated_types = {}
    for v in result.relationship_violations:
        key = (v.from_table, v.to_table)
        label_parts = []
        if v.rule_id == "W-003":
            label_parts.append("M:M")
        if v.rule_id == "W-004":
            label_parts.append("BIDIR")
        if v.rule_id == "W-005":
            label_parts.append("FACT-FACT")
        tag = " + ".join(label_parts) if label_parts else "⚠️"
        violated[key] = tag
        violated[(v.to_table, v.from_table)] = tag
        violated_types[key] = v.rule_id
        violated_types[(v.to_table, v.from_table)] = v.rule_id

    tables = set()
    for rel in result.metadata.relationships_detail:
        tables.add(rel["from_table"])
        tables.add(rel["to_table"])

    dims = sorted([t for t in tables if _classify_table(t) == "dim"])
    facts = sorted([t for t in tables if _classify_table(t) == "fact"])
    others = sorted([t for t in tables if _classify_table(t) == "other"])

    lines = [
        "%%{init: {'theme': 'base', 'themeVariables': { 'fontSize': '14px', 'fontFamily': 'Inter, Segoe UI, sans-serif', 'primaryColor': '#dbeafe', 'lineColor': '#94a3b8', 'edgeLabelBackground': '#f8fafc', 'clusterBkg': '#f8fafc', 'clusterBorder': '#cbd5e1' }, 'flowchart': {'useMaxWidth': false, 'curve': 'monotoneX', 'padding': 30, 'nodeSpacing': 50, 'rankSpacing': 80}}}%%",
        "flowchart LR",
    ]

    table_to_node = {}
    if dims:
        lines.append(f'    subgraph dims["📐 DIMENSIONS ({len(dims)})" ]')
        lines.append("        direction TB")
        for i, t in enumerate(dims):
            node_id = f"D{i}"
            table_to_node[t] = node_id
            lines.append(f'        {node_id}(["{t}"])')
        lines.append("    end")

    if facts:
        lines.append(f'    subgraph facts["📊 FACTS ({len(facts)})" ]')
        lines.append("        direction TB")
        for i, t in enumerate(facts):
            node_id = f"F{i}"
            table_to_node[t] = node_id
            lines.append(f'        {node_id}[["{t}"]]')
        lines.append("    end")

    if others:
        lines.append(f'    subgraph other["📁 OTHER ({len(others)})" ]')
        lines.append("        direction TB")
        for i, t in enumerate(others):
            node_id = f"O{i}"
            table_to_node[t] = node_id
            lines.append(f'        {node_id}["{t}"]')
        lines.append("    end")

    ok_links = []
    problem_links = []
    link_idx = 0

    for rel in result.metadata.relationships_detail:
        from_node = table_to_node.get(rel["from_table"], "?")
        to_node = table_to_node.get(rel["to_table"], "?")
        if from_node == "?" or to_node == "?":
            continue

        pair = (rel["from_table"], rel["to_table"])

        from_card = (rel.get("from_cardinality") or "").strip().lower()
        to_card = (rel.get("to_cardinality") or "").strip().lower()
        if from_card == "many" and to_card == "many":
            card_label = "N:N"
        elif to_card == "many":
            card_label = "1:N"
        elif from_card == "many":
            card_label = "N:1"
        else:
            card_label = "1:1"

        cross = (rel.get("cross_filtering") or "").strip().lower()
        is_bidir = cross in ("both", "bothdirections")

        if pair in violated:
            tag = violated[pair]
            label = f"⚠ {tag}"
            if is_bidir and "BIDIR" not in tag:
                label += " ↔"
            lines.append(f'    {from_node} <-.-> |"{label}"| {to_node}')
            problem_links.append(link_idx)
        else:
            label = card_label
            if is_bidir:
                label += " ↔"
            lines.append(f'    {from_node} -->|"{label}"| {to_node}')
            ok_links.append(link_idx)
        link_idx += 1

    # Styles — nodes
    for i in range(len(dims)):
        lines.append(f"    style D{i} fill:#dbeafe,stroke:#3b82f6,stroke-width:2px,color:#1e40af")
    for i in range(len(facts)):
        lines.append(f"    style F{i} fill:#dcfce7,stroke:#22c55e,stroke-width:2px,color:#166534")
    for i in range(len(others)):
        lines.append(f"    style O{i} fill:#fef3c7,stroke:#f59e0b,stroke-width:2px,color:#92400e")

    # Styles — subgraphs
    lines.append("    style dims fill:#f0f9ff,stroke:#93c5fd,stroke-width:2px,rx:12")
    lines.append("    style facts fill:#f0fdf4,stroke:#86efac,stroke-width:2px,rx:12")
    if others:
        lines.append("    style other fill:#fffbeb,stroke:#fcd34d,stroke-width:2px,rx:12")

    # Styles — links
    if ok_links:
        lines.append(f"    linkStyle {','.join(str(i) for i in ok_links)} stroke:#22c55e,stroke-width:2px")
    if problem_links:
        lines.append(f"    linkStyle {','.join(str(i) for i in problem_links)} stroke:#ef4444,stroke-width:3px,stroke-dasharray:5")

    return "\n".join(lines)


def _highlight_dax(expr: str) -> str:
    """Apply syntax highlighting to a DAX expression. Returns safe HTML string.

    Single-pass tokenizer — processes each token once to avoid double-wrapping.
    """
    DAX_KEYWORDS = {
        'VAR', 'RETURN', 'IF', 'ELSE', 'SWITCH', 'TRUE', 'FALSE',
        'BLANK', 'IN', 'NOT', 'AND', 'OR', 'EVALUATE', 'DEFINE',
    }
    # Token groups (order matters — more specific first)
    TOKEN_RE = re.compile(
        r'(/\*[\s\S]*?\*/)'          # G1: block comment
        r'|(//[^\n]*)'               # G2: line comment
        r'|("(?:[^"\\]|\\.)*")'      # G3: string literal
        r'|\b([A-Z][A-Z0-9_.]*)\b'  # G4: uppercase identifier
        r'|(\b\d+(?:\.\d+)?\b)'     # G5: number
        r'|([\s\S])',                # G6: any other single char (catch-all)
        re.DOTALL,
    )

    def _tok(m: re.Match) -> str:
        block_c, line_c, string, ident, num, other = m.groups()
        if block_c or line_c:
            return f'<span class="dax-comment">{_html.escape(block_c or line_c)}</span>'
        if string:
            return f'<span class="dax-str">{_html.escape(string)}</span>'
        if ident:
            safe_id = _html.escape(ident)
            if ident in DAX_KEYWORDS:
                return f'<span class="dax-kw">{safe_id}</span>'
            # Is it a function call? Check what follows in the original string
            rest = expr[m.end():m.end() + 5].lstrip()
            if rest.startswith('('):
                return f'<span class="dax-fn">{safe_id}</span>'
            return safe_id
        if num:
            return f'<span class="dax-num">{_html.escape(num)}</span>'
        return _html.escape(other or '')

    highlighted = TOKEN_RE.sub(_tok, expr)
    lines = highlighted.split('\n')
    return '\n'.join(f'<span class="dax-line">{ln}</span>' for ln in lines)





def _compute_dax_complexity(result: AuditResult) -> list[dict]:
    """Compute DAX complexity score for Top 10 measures."""
    if not result.metadata:
        return []

    items = []
    for m in result.metadata.measures_detail:
        expr = m.get("expression", "") or ""
        if not expr.strip():
            continue
        line_count = len(expr.strip().split("\n"))
        funcs = len(re.findall(r'[A-Z]{2,}\s*\(', expr))
        nesting = max(0, expr.count("(") // 2)

        score = round((line_count * 0.3) + (funcs * 0.4) + (nesting * 0.3), 1)
        if score >= 2.0:
            category = "🔴 Complex" if score >= 20 else "🟡 Moderate" if score >= 7 else "🟢 Simple"
            items.append({
                "name": m["name"],
                "lines": line_count,
                "functions": funcs,
                "nesting": nesting,
                "score": score,
                "category": category,
                "badge_class": "badge-error" if score >= 20 else "badge-warning" if score >= 7 else "badge-success",
                "expression": expr,
                "expression_html": _highlight_dax(expr),
            })

    items.sort(key=lambda x: -x["score"])
    return items[:10]


def _aggregate_naming_by_table(result: AuditResult) -> list[dict]:
    """Group naming violations by table with count, examples, and full detail for expand."""
    table_data: dict[str, dict] = defaultdict(lambda: {"count": 0, "examples": [], "details": []})
    for v in result.naming_violations:
        entry = table_data[v.table]
        entry["count"] += 1
        if len(entry["examples"]) < 3:
            entry["examples"].append(v.column)
        entry["details"].append({
            "column": v.column,
            "current": v.current_name,
            "suggested": v.suggested_name,
            "prefix": v.suggested_prefix,
            "confidence": getattr(v, "confidence", "MEDIUM"),
            "alternatives": getattr(v, "suggested_alternatives", []),
        })

    rows = []
    for table, data in sorted(table_data.items(), key=lambda x: -x[1]["count"]):
        ttype = _classify_table(table)
        rows.append({
            "table": table,
            "type": "Dimension" if ttype == "dim" else "Fact" if ttype == "fact" else "Other",
            "type_class": "badge-info" if ttype == "dim" else "badge-error" if ttype == "fact" else "badge-warning",
            "count": data["count"],
            "examples": ", ".join(data["examples"]),
            "details": data["details"],
        })
    return rows


def _build_rules_catalog() -> list[dict]:
    """Build the full catalog of evaluation rules used by the engine."""
    return [
        # Naming
        {"id": "E-001", "category": "Naming", "severity": "BLOCKER", "severity_class": "badge-error",
         "description": "Column missing required semantic prefix",
         "detail": "Every column should start with a standardized prefix: cd_ (code), nm_ (name), ds_ (description), dt_ (date), fl_ (flag), vl_ (value), etc.",
         "source": "Naming Standards"},
        # Relationships
        {"id": "W-003", "category": "Relationships", "severity": "BLOCKER", "severity_class": "badge-error",
         "description": "Many-to-Many (N:N) Relationship",
         "detail": "M:M relationships cause duplication in DAX calculations. Should be replaced by bridge tables.",
         "source": "Star Schema Best Practice"},
        {"id": "W-004", "category": "Relationships", "severity": "BLOCKER", "severity_class": "badge-error",
         "description": "Bidirectional Cross-Filter (Both Directions)",
         "detail": "crossFilteringBehavior=bothDirections can generate ambiguity. Use CROSSFILTER() in DAX instead.",
         "source": "Star Schema Best Practice"},
        {"id": "W-005", "category": "Relationships", "severity": "BLOCKER", "severity_class": "badge-error",
         "description": "Fact-to-Fact Relationship",
         "detail": "Direct fact-to-fact links create context problems. Introduce a conformed dimension.",
         "source": "Star Schema Best Practice"},
        # DAX
        {"id": "D-005", "category": "DAX", "severity": "MEDIUM", "severity_class": "badge-warning",
         "description": "Hardcoded value in DAX expression",
         "detail": "Fixed years, rates and constants should be parameterized via a parameters table.",
         "source": "Advisory — Maintainability"},
        {"id": "D-016", "category": "DAX", "severity": "MEDIUM", "severity_class": "badge-warning",
         "description": "Division without DIVIDE()",
         "detail": "The / operator can cause #DIV/0. Use DIVIDE(numerator, denominator, alternate_value).",
         "source": "Advisory — DAX Best Practice"},
        {"id": "D-020", "category": "DAX", "severity": "LOW", "severity_class": "badge-info",
         "description": "Obsolete measure (contains keyword 'Delete', 'Remove', etc.)",
         "detail": "Measures marked for deletion should be removed from the model.",
         "source": "Advisory — Code Hygiene"},
        {"id": "D-021", "category": "DAX", "severity": "LOW", "severity_class": "badge-info",
         "description": "Excessive commented code (> 30% of lines)",
         "detail": "Excessive commented lines hinder maintenance. Clean up or document properly.",
         "source": "Advisory — Clean Code"},
        {"id": "D-022", "category": "DAX", "severity": "INFO", "severity_class": "badge-info",
         "description": "Measure without description (empty description)",
         "detail": "Every measure should have a description documenting its business logic.",
         "source": "Advisory — Documentation"},
        {"id": "D-030", "category": "DAX", "severity": "HIGH", "severity_class": "badge-error",
         "description": "FILTER() applied over entire table",
         "detail": "FILTER(Table, ...) materializes the entire table in memory. Use direct filter in CALCULATE.",
         "source": "SQLBI — Performance"},
        {"id": "D-031", "category": "DAX", "severity": "HIGH", "severity_class": "badge-error",
         "description": "Unnecessary iterator (SUMX where SUM suffices)",
         "detail": "SUMX(Table, Table[Col]) is equivalent to SUM(Table[Col]) but forces row-by-row evaluation.",
         "source": "SQLBI — Performance"},
        {"id": "D-032", "category": "DAX", "severity": "HIGH", "severity_class": "badge-error",
         "description": "Nested iterators — O(n²) risk",
         "detail": "X-functions inside X-functions generate quadratic complexity. Pre-aggregate with SUMMARIZE.",
         "source": "SQLBI — Performance"},
        {"id": "D-033", "category": "DAX", "severity": "HIGH", "severity_class": "badge-error",
         "description": "Excessively complex measure (score ≥ 20)",
         "detail": "Measures with many lines, functions and nesting hinder engine optimization. Refactor into sub-measures.",
         "source": "Advisory — Maintainability & Performance"},
        {"id": "D-035", "category": "DAX", "severity": "MEDIUM", "severity_class": "badge-warning",
         "description": "IFERROR / ISERROR usage",
         "detail": "IFERROR masks all errors silently and can force full expression materialization. Use DIVIDE() with fallback or handle specific cases.",
         "source": "Microsoft BPA — Anti-Pattern"},
        {"id": "D-036", "category": "DAX", "severity": "LOW", "severity_class": "badge-info",
         "description": "Duplicate measure expression",
         "detail": "Two or more measures with identical expressions create confusion and risk divergent maintenance.",
         "source": "Microsoft BPA — Maintenance"},
        {"id": "D-037", "category": "DAX", "severity": "LOW", "severity_class": "badge-info",
         "description": "Direct alias measure (no operation)",
         "detail": "Measure whose entire expression is a reference to another measure ([OtherMeasure]) adds noise without value.",
         "source": "Microsoft BPA — Maintenance"},
        # Relationships (additional)
        {"id": "W-006", "category": "Relationships", "severity": "MEDIUM", "severity_class": "badge-warning",
         "description": "Inactive relationship never activated",
         "detail": "Relationship with isActive=false that is never referenced via USERELATIONSHIP() in any measure. Dead weight in the model.",
         "source": "Microsoft BPA — Maintenance"},
        # Governance
        {"id": "G-002", "category": "Governance", "severity": "LOW", "severity_class": "badge-info",
         "description": "Measure without Display Folder",
         "detail": "Display Folders organize measures by theme, making navigation easier in Power BI.",
         "source": "Advisory — Organization"},
    ]


def _build_recommendations(result: AuditResult) -> dict[str, list[dict]]:
    recs: dict[str, list[dict]] = defaultdict(list)

    # Naming (grouped)
    table_violations: dict[str, int] = defaultdict(int)
    for v in result.naming_violations:
        table_violations[v.table] += 1
    total_naming = len(result.naming_violations)
    total_files = len(table_violations)
    if total_naming > 0:
        recs["CRITICAL"].append({
            "id": f"REC-NOM-001...{total_files:03d}",
            "title": f"Apply semantic prefixes to {total_naming} columns",
            "action": "Rename columns in .tmdl files following naming standards: dt_ (dates), cd_ (codes), nm_ (names), vl_ (values).",
            "file": f"{total_files} .tmdl files",
            "effort": "HIGH",
            "ref": "Naming Standards",
            "before": "Date, Year, AMOUNT",
            "after": "dt_date, nu_year, vl_amount",
        })

    # M:M
    mm_violations = [v for v in result.relationship_violations if v.rule_id == "W-003"]
    if mm_violations:
        recs["CRITICAL"].append({
            "id": f"REC-REL-001...{len(mm_violations):03d}",
            "title": f"Eliminate {len(mm_violations)} Many-to-Many relationships",
            "action": "Create bridge table bridge_* with unique cd_ key to replace each M:M relationship.",
            "file": "relationships.tmdl",
            "effort": "HIGH",
            "ref": "Star Schema Best Practice",
        })

    # Bidir
    bidir_violations = [v for v in result.relationship_violations if v.rule_id == "W-004"]
    if bidir_violations:
        recs["CRITICAL"].append({
            "id": f"REC-REL-{len(mm_violations)+1:03d}...{len(mm_violations)+len(bidir_violations):03d}",
            "title": f"Remove {len(bidir_violations)} bidirectional filters",
            "action": "Remove crossFilteringBehavior: bothDirections property. Use CROSSFILTER() in DAX if needed.",
            "file": "relationships.tmdl",
            "effort": "LOW",
            "ref": "Star Schema Best Practice",
        })

    # Fact-to-Fact
    fact_to_fact_violations = [v for v in result.relationship_violations if v.rule_id == "W-005"]
    if fact_to_fact_violations:
        recs["CRITICAL"].append({
            "id": "REC-REL-FACT-001",
            "title": f"Restructure {len(fact_to_fact_violations)} fact-to-fact relationships",
            "action": "Eliminate direct fact-to-fact links: introduce conformed dimension or bridge table.",
            "file": "relationships.tmdl",
            "effort": "HIGH",
            "ref": "Star Schema Best Practice",
        })

    # Obsolete measures
    obsolete = [v for v in result.dax_violations if v.rule_id == "D-020"]
    if obsolete:
        recs["HIGH"].append({
            "id": "REC-DAX-001",
            "title": f"Remove {len(obsolete)} obsolete measures",
            "action": f"Delete measures marked as 'Delete': {', '.join(v.measure for v in obsolete[:3])}.",
            "file": ".tmdl measure files",
            "effort": "LOW",
            "ref": "Advisory — Code Hygiene",
        })

    # Hardcoded
    hardcoded = [v for v in result.dax_violations if v.rule_id == "D-005"]
    if hardcoded:
        recs["MEDIUM"].append({
            "id": "REC-DAX-002",
            "title": f"Parameterize {len(hardcoded)} hardcoded values",
            "action": "Move fixed years and rates to a parameters table.",
            "file": ".tmdl measure files",
            "effort": "MEDIUM",
            "ref": "Advisory — Maintainability",
            "before": "FILTER(Table, [Year] = 2023)",
            "after": "FILTER(Table, [Year] = MAX(param[CurrentYear]))",
        })

    # Bare divide
    divide_count = sum(1 for v in result.dax_violations if v.rule_id == "D-016")
    if divide_count > 0:
        recs["MEDIUM"].append({
            "id": "REC-DAX-003",
            "title": f"Replace / with DIVIDE() in {divide_count} measures",
            "action": "Replace / operator with DIVIDE() function to prevent #DIV/0.",
            "file": ".tmdl measure files",
            "effort": "LOW",
            "ref": "Advisory — DAX Best Practice",
            "before": "[Total] / [Count]",
            "after": "DIVIDE([Total], [Count], 0)",
        })

    # FILTER on full table (D-030)
    filter_full = sum(1 for v in result.dax_violations if v.rule_id == "D-030")
    if filter_full > 0:
        recs["HIGH"].append({
            "id": "REC-DAX-004",
            "title": f"Replace FILTER() over entire table in {filter_full} measures",
            "action": "Replace FILTER(Table, condition) with KEEPFILTERS or direct predicate in CALCULATE.",
            "file": ".tmdl measure files",
            "effort": "MEDIUM",
            "ref": "Advisory — DAX Performance",
            "before": "CALCULATE([Sales], FILTER(Products, Products[Price] > 100))",
            "after": "CALCULATE([Sales], Products[Price] > 100)",
        })

    # Nested iterators (D-032)
    nested_iter = sum(1 for v in result.dax_violations if v.rule_id == "D-032")
    if nested_iter > 0:
        recs["HIGH"].append({
            "id": "REC-DAX-005",
            "title": f"Eliminate {nested_iter} nested iterators (O(n²) risk)",
            "action": "Refactor measures with SUMX/AVERAGEX inside SUMX. Use variables or SUMMARIZE to reduce complexity.",
            "file": ".tmdl measure files",
            "effort": "HIGH",
            "ref": "Advisory — DAX Performance",
        })

    # Complex measures (D-033)
    complex_m = sum(1 for v in result.dax_violations if v.rule_id == "D-033")
    if complex_m > 0:
        recs["HIGH"].append({
            "id": "REC-DAX-006",
            "title": f"Simplify {complex_m} excessively complex measures",
            "action": "Break large measures into smaller sub-measures. Use VAR/RETURN for readability.",
            "file": ".tmdl measure files",
            "effort": "HIGH",
            "ref": "Advisory — DAX Performance",
        })

    # Missing descriptions
    missing_desc = sum(1 for v in result.dax_violations if v.rule_id == "D-022")
    if missing_desc > 0:
        recs["LOW"].append({
            "id": "REC-GOV-002",
            "title": f"Document {missing_desc} measures",
            "action": 'Add description = "..." property to each measure explaining its business logic.',
            "file": "All .tmdl measure files",
            "effort": "MEDIUM",
            "ref": "Advisory — Documentation",
        })

    # Missing folders
    missing_folder = sum(1 for v in result.dax_violations if v.rule_id == "G-002")
    if missing_folder > 0:
        recs["LOW"].append({
            "id": "REC-GOV-003",
            "title": f"Organize {missing_folder} measure(s) into Display Folders",
            "action": "Add displayFolder property to group measures by theme.",
            "file": "All .tmdl files",
            "effort": "LOW",
            "ref": "Advisory — Organization",
        })

    # IFERROR/ISERROR (D-035)
    iferror_count = sum(1 for v in result.dax_violations if v.rule_id == "D-035")
    if iferror_count > 0:
        recs["MEDIUM"].append({
            "id": "REC-DAX-007",
            "title": f"Replace IFERROR/ISERROR in {iferror_count} measure(s)",
            "action": "Replace IFERROR() with DIVIDE(a, b, fallback) or explicit error handling per case.",
            "file": ".tmdl measure files",
            "effort": "LOW",
            "ref": "Microsoft BPA — Anti-Pattern",
            "before": "IFERROR([Sales] / [Count], 0)",
            "after": "DIVIDE([Sales], [Count], 0)",
        })

    # Duplicate measures (D-036)
    dup_count = sum(1 for v in result.dax_violations if v.rule_id == "D-036")
    if dup_count > 0:
        recs["LOW"].append({
            "id": "REC-DAX-008",
            "title": f"Remove {dup_count // 2} duplicate measure expression(s)",
            "action": "Identify pairs of measures with identical DAX and keep only the canonical one.",
            "file": ".tmdl measure files",
            "effort": "LOW",
            "ref": "Microsoft BPA — Maintenance",
        })

    # Alias measures (D-037)
    alias_count = sum(1 for v in result.dax_violations if v.rule_id == "D-037")
    if alias_count > 0:
        recs["LOW"].append({
            "id": "REC-DAX-009",
            "title": f"Remove {alias_count} alias measure(s)",
            "action": "Measures that simply reference [AnotherMeasure] with no operation should be removed.",
            "file": ".tmdl measure files",
            "effort": "LOW",
            "ref": "Microsoft BPA — Maintenance",
        })

    # Inactive unused relationships (W-006)
    inactive_unused = [v for v in result.relationship_violations if v.rule_id == "W-006"]
    if inactive_unused:
        recs["MEDIUM"].append({
            "id": "REC-REL-004",
            "title": f"Remove {len(inactive_unused)} unused inactive relationship(s)",
            "action": "Delete inactive relationships that are never activated via USERELATIONSHIP() in any measure.",
            "file": "relationships.tmdl",
            "effort": "LOW",
            "ref": "Microsoft BPA — Maintenance",
        })

    return dict(recs) if recs else {}


def _build_expandable_dax(result: AuditResult) -> dict[str, list[dict]]:
    """Group DAX violations by rule_id for expandable drill-through."""
    groups: dict[str, list[dict]] = defaultdict(list)
    rule_labels = {
        "D-005": "Hardcoded Values",
        "D-016": "Division without DIVIDE()",
        "D-020": "Obsolete Measures",
        "D-021": "Excessive Commented Code",
        "D-022": "Missing Description",
        "D-030": "FILTER() over Entire Table",
        "D-031": "Unnecessary Iterator",
        "D-032": "Nested Iterators (O(n²))",
        "D-033": "Excessively Complex Measure",
        "G-002": "Missing Display Folder",
    }
    severity_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    for v in result.dax_violations:
        groups[v.rule_id].append({
            "measure": v.measure,
            "table": v.table,
            "message": v.message,
            "detail": v.detail,
            "severity": v.severity,
        })
    unsorted = {
        rule_id: {
            "label": rule_labels.get(rule_id, rule_id),
            "count": len(violations),
            "severity": violations[0]["severity"] if violations else "LOW",
            "violations": violations,
        }
        for rule_id, violations in groups.items()
    }
    return dict(sorted(
        unsorted.items(),
        key=lambda item: (severity_order.get(item[1]["severity"], 9), item[0]),
    ))


def _build_critical_issues(result: AuditResult) -> list[dict[str, str]]:
    """Build a list of critical issue summaries for the executive summary.

    Returns dicts with 'count' and 'text' keys so the template can render
    the count inside <strong> without needing the ``| safe`` filter.
    """
    issues: list[dict[str, str]] = []
    naming_count = len(result.naming_violations)
    if naming_count > 0:
        issues.append({"count": f"{naming_count} columns", "text": "missing required semantic prefix"})

    mm = sum(1 for v in result.relationship_violations if v.rule_id == "W-003")
    if mm > 0:
        issues.append({"count": f"{mm} M:M relationships", "text": "causing duplication in calculations"})

    bidir = sum(1 for v in result.relationship_violations if v.rule_id == "W-004")
    if bidir > 0:
        issues.append({"count": f"{bidir} bidirectional relationships", "text": "with unpredictable filter propagation"})

    fact_to_fact = sum(1 for v in result.relationship_violations if v.rule_id == "W-005")
    if fact_to_fact > 0:
        issues.append({"count": f"{fact_to_fact} fact-to-fact relationships", "text": "with context ambiguity risk"})

    obsolete = sum(1 for v in result.dax_violations if v.rule_id == "D-020")
    if obsolete > 0:
        issues.append({"count": f"{obsolete} obsolete measures", "text": 'marked as "Delete"'})

    hardcoded = sum(1 for v in result.dax_violations if v.rule_id == "D-005")
    if hardcoded > 0:
        issues.append({"count": f"{hardcoded} hardcoded values", "text": "(fixed years, rates)"})

    filter_full = sum(1 for v in result.dax_violations if v.rule_id == "D-030")
    if filter_full > 0:
        issues.append({"count": f"{filter_full} FILTER() over entire table", "text": "causing full scans"})

    nested_iter = sum(1 for v in result.dax_violations if v.rule_id == "D-032")
    if nested_iter > 0:
        issues.append({"count": f"{nested_iter} nested iterators", "text": "with O(n²) complexity risk"})

    complex_m = sum(1 for v in result.dax_violations if v.rule_id == "D-033")
    if complex_m > 0:
        issues.append({"count": f"{complex_m} excessively complex measures", "text": "impacting performance"})

    return issues


# ── Severity classification by rule_id ──
_SEVERITY_MAP = {
    "E-001": "blocker",
    "W-003": "blocker", "W-004": "blocker", "W-005": "blocker",
    "W-006": "medium",
    "D-030": "high", "D-031": "high", "D-032": "high", "D-033": "high",
    "D-005": "medium", "D-016": "medium", "D-035": "medium",
    "D-020": "low", "D-021": "low", "D-022": "low",
    "D-036": "low", "D-037": "low",
    "G-002": "low",
}


def _build_severity_counts(result: AuditResult) -> dict:
    """Count violations by severity level (excludes advisories)."""
    counts = {"blocker": 0, "high": 0, "medium": 0, "low": 0}
    all_violations = (
        list(result.naming_violations)
        + [v for v in result.dax_violations if not v.is_advisory]
        + list(result.relationship_violations)
    )
    for v in all_violations:
        sev = _SEVERITY_MAP.get(v.rule_id, "low")
        counts[sev] += 1
    return counts


def _build_er_diagram_data(result: AuditResult) -> dict:
    """Build structured ER diagram data for the canvas card layout."""
    if not result.metadata or not result.metadata.relationships_detail:
        return {"tables": [], "relationships": []}

    # Collect tables involved in relationships
    rel_tables: set[str] = set()
    for rel in result.metadata.relationships_detail:
        rel_tables.add(rel["from_table"])
        rel_tables.add(rel["to_table"])


    # Build violation lookup — accumulate ALL tags per pair (a pair can have W-004 + W-005)
    _violated_tags: dict[tuple, list[str]] = {}
    for v in result.relationship_violations:
        key = (v.from_table, v.to_table)
        rev = (v.to_table, v.from_table)
        tag = ""
        if v.rule_id == "W-003":
            tag = "M:M"
        elif v.rule_id == "W-004":
            tag = "BIDIR"
        elif v.rule_id == "W-005":
            tag = "FACT→FACT"
        else:
            tag = "⚠"
        for k in (key, rev):
            if k not in _violated_tags:
                _violated_tags[k] = []
            if tag and tag not in _violated_tags[k]:
                _violated_tags[k].append(tag)

    violated = {k: " + ".join(v) for k, v in _violated_tags.items()}

    # Collect FK columns per table
    fk_cols: dict[str, set[str]] = defaultdict(set)
    pk_cols: dict[str, set[str]] = defaultdict(set)
    for rel in result.metadata.relationships_detail:
        fk_cols[rel["from_table"]].add(rel["from_column"])
        pk_cols[rel["to_table"]].add(rel["to_column"])

    # Build table entries
    tables = []
    for tname in sorted(rel_tables):
        ttype = _classify_table(tname)
        # Get columns for this table
        cols = [c["name"] for c in (result.metadata.columns_detail or []) if c["table"] == tname]
        tables.append({
            "name": tname,
            "type": ttype,
            "columns": cols[:8],  # limit for display
            "total_columns": len(cols),
            "pk_columns": sorted(pk_cols.get(tname, set())),
            "fk_columns": sorted(fk_cols.get(tname, set())),
        })

    # Build relationship entries
    relationships = []
    for rel in result.metadata.relationships_detail:
        from_card = (rel.get("from_cardinality") or "").strip().lower()
        to_card = (rel.get("to_cardinality") or "").strip().lower()
        if from_card == "many" and to_card == "many":
            card_label = "M:M"
        elif to_card == "many":
            card_label = "1:N"
        elif from_card == "many":
            card_label = "N:1"
        else:
            card_label = "1:1"

        cross = (rel.get("cross_filtering") or "").strip().lower()
        is_bidir = cross in ("both", "bothdirections")

        pair = (rel["from_table"], rel["to_table"])
        relationships.append({
            "from_table": rel["from_table"],
            "from_column": rel["from_column"],
            "to_table": rel["to_table"],
            "to_column": rel["to_column"],
            "cardinality": card_label,
            "is_bidir": is_bidir,
            "is_active": rel.get("is_active", True),
            "has_violation": pair in violated,
            "violation_tag": violated.get(pair, ""),
        })

    return {"tables": tables, "relationships": relationships}


_report_env = Environment(loader=BaseLoader(), autoescape=True)
_report_template = None


def _get_report_template():
    """Lazy-load and cache the report template."""
    global _report_template
    if _report_template is None:
        template_file = Path(__file__).parent / "template.html"
        template_str = template_file.read_text(encoding="utf-8")
        _report_template = _report_env.from_string(template_str)
    return _report_template


def render_report(result: AuditResult) -> str:
    """Render AuditResult into a standalone HTML report string."""
    template = _get_report_template()

    sc = result.score
    context = {
        "report_name": result.report_name,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "engine_version": __version__,
        "score": asdict(sc),
        "score_diagnostics": asdict(result.score_diagnostics),
        "score_color": _score_color(sc.overall),
        "grade_color": _score_color(sc.overall),
        "summary": {
            "total_tables": result.metadata.total_tables if result.metadata else 0,
            "total_columns": result.metadata.total_columns if result.metadata else 0,
            "total_measures": result.metadata.total_measures if result.metadata else 0,
            "total_relationships": result.metadata.total_relationships if result.metadata else 0,
        },
        "violation_counts": {
            "naming": len(result.naming_violations),
            "dax": len([v for v in result.dax_violations if not v.is_advisory]),
            "dax_advisories": len([v for v in result.dax_violations if v.is_advisory]),
            "relationships": len(result.relationship_violations),
            "total": len(result.naming_violations) + len([v for v in result.dax_violations if not v.is_advisory]) + len(result.relationship_violations),
        },
        "severity_counts": _build_severity_counts(result),
        "naming_by_table": _aggregate_naming_by_table(result),
        "naming_violations": [asdict(v) for v in result.naming_violations],
        "dax_violations": [asdict(v) for v in result.dax_violations],
        "relationship_violations": [asdict(v) for v in result.relationship_violations],
        "mermaid_chart": _generate_mermaid(result),
        "er_diagram_data": _build_er_diagram_data(result),
        "dax_stats": asdict(result.dax_stats),
        "dax_complexity": _compute_dax_complexity(result),
        "expandable_dax": _build_expandable_dax(result),
        "rules_catalog": _build_rules_catalog(),
        "recommendations": _build_recommendations(result),
        "critical_issues": _build_critical_issues(result),
        "roles": result.metadata.roles_detail if result.metadata else [],
        "has_rls": result.metadata.has_rls if result.metadata else False,
        "enabled_categories": result.enabled_categories,
        "score_colors": {
            "naming": _score_class(sc.naming),
            "dax": _score_class(sc.dax),
            "dax_quality": _score_class(sc.dax_quality),
            "dax_performance": _score_class(sc.dax_performance),
            "relationships": _score_class(sc.relationships),
            "rel_structure": _score_class(sc.rel_structure),
            "rel_performance": _score_class(sc.rel_performance),
            "governance": _score_class(sc.governance),
        },
        "audit_json": json.dumps({
            "naming_violations": [asdict(v) for v in result.naming_violations],
            "dax_violations": [asdict(v) for v in result.dax_violations if not v.is_advisory],
            "dax_advisories": [asdict(v) for v in result.dax_violations if v.is_advisory],
            "relationship_violations": [asdict(v) for v in result.relationship_violations],
            "score": asdict(sc),
            "severity_counts": _build_severity_counts(result),
            "violation_counts": {
                "naming": len(result.naming_violations),
                "dax": len([v for v in result.dax_violations if not v.is_advisory]),
                "dax_advisories": len([v for v in result.dax_violations if v.is_advisory]),
                "relationships": len(result.relationship_violations),
                "total": len(result.naming_violations) + len([v for v in result.dax_violations if not v.is_advisory]) + len(result.relationship_violations),
            },
        }, ensure_ascii=True),
    }

    return template.render(**context)
