"""
DAX Rules — PBI Score Engine
Validates DAX expressions for best practices and code hygiene.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class DaxViolation:
    rule_id: str
    rec_id: str
    table: str
    measure: str
    severity: str
    message: str
    detail: str = ""
    is_advisory: bool = False


OBSOLETE_KEYWORDS = [
    "excluir", "excluir_", "deletar", "teste", "test_", "old_", "backup",
    "antigo", "temp_", "tmp_", "desconsiderar",
]

HARDCODED_PATTERN = re.compile(
    r"""
    (?:DIVIDE\s*\(.*?,\s*(\d+\.?\d*)\s*\))  # DIVIDE(..., 5.39)
    |
    (?:/\s*(\d+\.?\d+))                       # / 5.39
    |
    (?:=\s*(\d{4})\b)                         # = 2021 (year hardcoded)
    """,
    re.VERBOSE | re.IGNORECASE,
)

# Match excessive consecutive comment lines (>= 5 lines of // or block /* */)
BLOCK_COMMENT_PATTERN = re.compile(r"(/\*[\s\S]*?\*/)")
LINE_COMMENT_PATTERN = re.compile(r"^\s*//")

# ── Performance anti-pattern detection ──
# D-030: FILTER() applied to entire table instead of column predicate
FILTER_FULL_TABLE = re.compile(
    r"FILTER\s*\(\s*(?:'[^']+?'|[A-Za-z_]\w*)\s*,",
    re.IGNORECASE,
)

# D-031: Unnecessary iterator — SUMX(T, T[Col]) where SUM(T[Col]) would suffice
UNNECESSARY_ITERATOR = re.compile(
    r"(SUMX|AVERAGEX|MINX|MAXX)\s*\(\s*(?:'[^']+?'|[A-Za-z_]\w*)\s*,\s*(?:'[^']+?'|[A-Za-z_]\w*)\[\w+\]\s*\)",
    re.IGNORECASE,
)

# D-032: Nested iterators — an X-function inside another X-function
ITERATOR_FUNCS = re.compile(
    r"\b(SUMX|AVERAGEX|COUNTX|MINX|MAXX|RANKX|PRODUCTX|CONCATENATEX|ADDCOLUMNS|GENERATE)\s*\(",
    re.IGNORECASE,
)

# D-035: IFERROR / ISERROR usage — anti-pattern (Microsoft BPA)
IFERROR_PATTERN = re.compile(r"\b(IFERROR|ISERROR)\s*\(", re.IGNORECASE)

# D-037: Direct alias — measure whose entire expression is just [AnotherMeasure]
ALIAS_PATTERN = re.compile(r"^\s*\[([^\]]+)\]\s*$")

# D-038: Multiple iterators in SWITCH/IF branches (redundant table scans)
BRANCHED_ITERATOR = re.compile(
    r"\b(SUMX|AVERAGEX|COUNTX|MINX|MAXX|RANKX|PRODUCTX|CONCATENATEX)\s*\(",
    re.IGNORECASE,
)

# D-039: Nested IF chains (>= 3 levels) — should be SWITCH
NESTED_IF = re.compile(r"\bIF\s*\(", re.IGNORECASE)


def _strip_string_literals(text: str) -> str:
    """Remove content inside DAX string literals (double-quoted) to avoid false positives."""
    result: list[str] = []
    in_string = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == '"':
            if in_string:
                # Check for escaped quote ("")
                if i + 1 < len(text) and text[i + 1] == '"':
                    i += 2
                    continue
                in_string = False
                result.append('"')
            else:
                in_string = True
                result.append('"')
            i += 1
        elif in_string:
            # Replace string content with a space (preserves structure, removes literals)
            result.append(" ")
            i += 1
        else:
            result.append(ch)
            i += 1
    return "".join(result)


# Pattern: / followed by optional whitespace and a numeric constant (int or decimal)
_DIV_BY_CONSTANT = re.compile(r"/\s*\d+\.?\d*\s*(?:[,)\s+\-*]|$)")


def _check_divide(measure: dict) -> DaxViolation | None:
    """D-016: Check if measure uses / instead of DIVIDE()."""
    expr = measure["expression"]
    if not expr:
        return None

    lines = expr.split("\n")
    for line in lines:
        stripped = line.strip()
        # Skip comment lines
        if stripped.startswith("//") or stripped.startswith("--"):
            continue
        # Skip DIVIDE() calls themselves
        if "DIVIDE(" in stripped.upper() or "DIVIDE (" in stripped.upper():
            continue
        # Remove string literals so FORMAT("MMM/yy") and "/" concatenations don't trigger
        cleaned = _strip_string_literals(stripped)
        # Skip block comment markers
        if "//" in cleaned or "/*" in cleaned:
            continue
        if "/" not in cleaned:
            continue
        # Skip division by numeric constant (e.g. [x] / 100) — no zero-division risk
        if _DIV_BY_CONSTANT.search(cleaned):
            continue
        return DaxViolation(
            rule_id="D-016",
            rec_id="REC-DAX-001",
            table=measure["table"],
            measure=measure["name"],
            severity="LOW",
            message=f"Measure '{measure['name']}' uses '/' instead of DIVIDE()",
            detail=f"Line: {stripped[:100]}",
        )
    return None


def _check_hardcoded(measure: dict) -> list[DaxViolation]:
    """D-005: Check for hardcoded values (magic numbers)."""
    expr = measure["expression"]
    if not expr:
        return []

    violations = []
    # Common hardcoded patterns: specific exchange rates, years
    matches = HARDCODED_PATTERN.findall(expr)
    seen_values = set()

    for groups in matches:
        for val in groups:
            if val and val not in seen_values:
                try:
                    num = float(val)
                    # Skip common non-magic numbers
                    if num in (0, 1, 12, 100, 1000):
                        continue
                    seen_values.add(val)
                    violations.append(
                        DaxViolation(
                            rule_id="D-005",
                            rec_id="REC-DAX-002",
                            table=measure["table"],
                            measure=measure["name"],
                            severity="MEDIUM",
                            message=f"Hardcoded value '{val}' found in '{measure['name']}'",
                            detail="Move to param_parameters table",
                        )
                    )
                except ValueError:
                    pass

    return violations


def _check_obsolete(measure: dict) -> DaxViolation | None:
    """D-020: Check if measure is potentially obsolete."""
    name_lower = measure["name"].lower()
    for keyword in OBSOLETE_KEYWORDS:
        if keyword in name_lower:
            return DaxViolation(
                rule_id="D-020",
                rec_id="REC-DAX-003",
                table=measure["table"],
                measure=measure["name"],
                severity="LOW",
                message=f"Measure '{measure['name']}' appears obsolete (contains '{keyword}')",
                detail="Remove from model if not in use",
            )
    return None


def _check_excessive_comments(measure: dict) -> DaxViolation | None:
    """D-021: Check for excessive commented-out code."""
    expr = measure["expression"]
    if not expr:
        return None

    lines = expr.split("\n")
    comment_lines = 0
    total_lines = 0

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        total_lines += 1
        if stripped.startswith("//") or stripped.startswith("--"):
            comment_lines += 1

    # Also count block comments
    block_matches = BLOCK_COMMENT_PATTERN.findall(expr)
    for block in block_matches:
        comment_lines += block.count("\n") + 1

    if total_lines > 0 and comment_lines >= 5 and (comment_lines / total_lines) > 0.3:
        return DaxViolation(
            rule_id="D-021",
            rec_id="REC-DAX-004",
            table=measure["table"],
            measure=measure["name"],
            severity="LOW",
            message=f"Measure '{measure['name']}' contains excessive commented-out code ({comment_lines}/{total_lines} lines)",
            detail="Clean up commented-out code blocks",
        )
    return None


def _check_missing_description(measure: dict) -> DaxViolation | None:
    """D-022: Check if measure lacks a description."""
    if not measure.get("description"):
        return DaxViolation(
            rule_id="D-022",
            rec_id="REC-DAX-005",
            table=measure["table"],
            measure=measure["name"],
            severity="INFO",
            message=f"Measure '{measure['name']}' has no description property",
            detail="Add description property in .tmdl",
            is_advisory=True,
        )
    return None


def _check_missing_display_folder(measure: dict) -> DaxViolation | None:
    """G-002: Check if measure lacks a displayFolder."""
    if not measure.get("display_folder"):
        return DaxViolation(
            rule_id="G-002",
            rec_id="REC-GOV-002",
            table=measure["table"],
            measure=measure["name"],
            severity="LOW",
            message=f"Measure '{measure['name']}' has no displayFolder",
            detail="Organize measures into thematic folders",
            is_advisory=True,
        )
    return None


_VAR_NAMES_RE = re.compile(r"\bVAR\s+(\w+)", re.IGNORECASE)


def _check_filter_full_table(measure: dict) -> DaxViolation | None:
    """D-030: Detect FILTER() applied to an entire table instead of a column predicate."""
    expr = measure.get("expression") or ""
    if not expr:
        return None

    # Collect VAR names defined in the expression — FILTER over a VAR
    # is filtering a pre-aggregated result, not scanning an entire table.
    var_names = {v.lower() for v in _VAR_NAMES_RE.findall(expr)}

    for match in FILTER_FULL_TABLE.finditer(expr):
        # Extract the table/var identifier from the match
        inner = match.group(0)
        # Parse the first argument (table name or var)
        arg_match = re.search(r"FILTER\s*\(\s*(?:'([^']+?)'|([A-Za-z_]\w*))", inner, re.IGNORECASE)
        if not arg_match:
            continue
        first_arg = (arg_match.group(1) or arg_match.group(2) or "").strip()
        if first_arg.lower() in var_names:
            continue  # FILTER over a VAR — not a performance issue
        snippet = match.group(0)[:80]
        return DaxViolation(
            rule_id="D-030",
            rec_id="REC-DAX-006",
            table=measure["table"],
            measure=measure["name"],
            severity="HIGH",
            message=f"Measure '{measure['name']}' uses FILTER() over entire table",
            detail=f"Replace FILTER(Table, ...) with a direct predicate in CALCULATE. Snippet: {snippet}",
        )
    return None


def _check_unnecessary_iterator(measure: dict) -> DaxViolation | None:
    """D-031: Detect SUMX/AVERAGEX with a single column reference (SUM/AVERAGE would suffice)."""
    expr = measure.get("expression") or ""
    if not expr:
        return None
    match = UNNECESSARY_ITERATOR.search(expr)
    if match:
        func_name = match.group(1).upper()
        simple = func_name.replace("X", "")
        return DaxViolation(
            rule_id="D-031",
            rec_id="REC-DAX-007",
            table=measure["table"],
            measure=measure["name"],
            severity="HIGH",
            message=f"Measure '{measure['name']}' uses unnecessary {func_name}() — {simple}() would suffice",
            detail=f"Replace {func_name}(Table, Table[Col]) with {simple}(Table[Col])",
        )
    return None


def _check_nested_iterators(measure: dict) -> DaxViolation | None:
    """D-032: Detect nested iterator functions (X inside X) — O(n²) risk."""
    expr = measure.get("expression") or ""
    if not expr:
        return None
    matches = list(ITERATOR_FUNCS.finditer(expr))
    if len(matches) < 2:
        return None

    # Check if any iterator call starts while a prior iterator's parens are still open
    for i, m in enumerate(matches[1:], 1):
        pos = m.start()
        # Count open parens from the FIRST iterator up to this point
        first_start = matches[0].end()
        segment = expr[first_start:pos]
        depth = segment.count("(") - segment.count(")") + 1  # +1 for the first iterator's own paren
        if depth >= 1:
            funcs_found = [x.group(1) for x in matches[:3]]
            return DaxViolation(
                rule_id="D-032",
                rec_id="REC-DAX-008",
                table=measure["table"],
                measure=measure["name"],
                severity="HIGH",
                message=f"Measure '{measure['name']}' contains nested iterators — O(n²) risk",
                detail=f"Functions detected: {', '.join(funcs_found)}. Consider pre-aggregating with SUMMARIZE",
            )
    return None


def _check_complex_measure(measure: dict) -> DaxViolation | None:
    """D-033: Flag measures with high complexity score (≥ 20)."""
    expr = measure.get("expression") or ""
    if not expr.strip():
        return None
    lines = len(expr.strip().split("\n"))
    funcs = len(re.findall(r'[A-Z]{2,}\s*\(', expr))
    nesting = max(0, expr.count("(") // 2)
    complexity_score = round((lines * 0.3) + (funcs * 0.4) + (nesting * 0.3), 1)
    if complexity_score >= 20:
        return DaxViolation(
            rule_id="D-033",
            rec_id="REC-DAX-009",
            table=measure["table"],
            measure=measure["name"],
            severity="HIGH",
            message=f"Measure '{measure['name']}' is very complex (score {complexity_score})",
            detail=f"Lines: {lines}, Functions: {funcs}, Nesting: {nesting}. Refactor into sub-measures",
        )
    return None


def _check_iferror(measure: dict) -> DaxViolation | None:
    """D-035: Detect IFERROR/ISERROR usage — prefer DIVIDE() or explicit handling."""
    expr = measure.get("expression") or ""
    m = IFERROR_PATTERN.search(expr)
    if m:
        func = m.group(1).upper()
        return DaxViolation(
            rule_id="D-035",
            rec_id="REC-DAX-010",
            table=measure["table"],
            measure=measure["name"],
            severity="MEDIUM",
            message=f"Measure '{measure['name']}' uses {func}() — prefer DIVIDE() or explicit error handling",
            detail=f"{func} masks all errors silently. Use DIVIDE(a, b, fallback) for division or handle specific cases.",
        )
    return None


# Suffixes used for data bar / conditional formatting wrappers — intentional aliases
_DATABAR_SUFFIXES = ("_barra", "_bar", "_databar")


def _check_alias_measure(measure: dict) -> DaxViolation | None:
    """D-037: Detect measures that are direct aliases of another measure."""
    expr = measure.get("expression") or ""
    m = ALIAS_PATTERN.match(expr)
    if m:
        name_lower = measure["name"].lower()
        # Data bar wrappers are intentional — skip
        if any(name_lower.endswith(sfx) for sfx in _DATABAR_SUFFIXES):
            return None
        referenced = m.group(1)
        return DaxViolation(
            rule_id="D-037",
            rec_id="REC-DAX-012",
            table=measure["table"],
            measure=measure["name"],
            severity="LOW",
            message=f"Measure '{measure['name']}' is a direct alias of '[{referenced}]' — no operation applied",
            detail="Remove this measure and reference the original directly.",
        )
    return None


def _check_duplicate_measures(measures: list[dict]) -> list[DaxViolation]:
    """D-036: Detect measures with identical expressions."""
    violations: list[DaxViolation] = []
    normalized: dict[str, list[dict]] = {}
    for m in measures:
        expr = (m.get("expression") or "").strip()
        if not expr:
            continue
        key = re.sub(r"\s+", " ", expr.lower())
        normalized.setdefault(key, []).append(m)
    for _key, group in normalized.items():
        if len(group) >= 2:
            names = [g["name"] for g in group]
            for g in group:
                others = [n for n in names if n != g["name"]]
                violations.append(
                    DaxViolation(
                        rule_id="D-036",
                        rec_id="REC-DAX-011",
                        table=g["table"],
                        measure=g["name"],
                        severity="LOW",
                        message=f"Measure '{g['name']}' has identical expression to '{others[0]}'",
                        detail="Remove duplicate and reference the original measure instead.",
                    )
                )
    return violations


def _check_branched_iterators(measure: dict) -> DaxViolation | None:
    """D-038: Detect multiple iterator calls in SWITCH/IF branches — redundant scans."""
    expr = measure.get("expression") or ""
    if not expr:
        return None
    matches = BRANCHED_ITERATOR.findall(expr)
    if len(matches) >= 3:
        return DaxViolation(
            rule_id="D-038",
            rec_id="REC-DAX-013",
            table=measure["table"],
            measure=measure["name"],
            severity="HIGH",
            message=f"Measure '{measure['name']}' has {len(matches)} iterator calls — redundant table scans",
            detail=f"Iterators found: {', '.join(matches[:5])}. Pre-compute with VAR + ADDCOLUMNS to scan once.",
        )
    return None


def _check_nested_if_chain(measure: dict) -> DaxViolation | None:
    """D-039: Detect nested IF chains (>= 4 levels) that should be SWITCH."""
    expr = measure.get("expression") or ""
    if not expr:
        return None
    if_count = len(NESTED_IF.findall(expr))
    if if_count >= 4:
        return DaxViolation(
            rule_id="D-039",
            rec_id="REC-DAX-014",
            table=measure["table"],
            measure=measure["name"],
            severity="MEDIUM",
            message=f"Measure '{measure['name']}' has {if_count} nested IF() calls — use SWITCH instead",
            detail="Nested IF chains prevent DAX optimizer short-circuit. Refactor to SWITCH(TRUE(), ...).",
        )
    return None


def check_dax_rules(measures: list[dict]) -> list[DaxViolation]:
    """Run all DAX validation rules against a list of measures.

    Args:
        measures: list of dicts with keys: table, name, expression, display_folder, description

    Returns:
        list of DaxViolation objects
    """
    violations: list[DaxViolation] = []

    for m in measures:
        v = _check_divide(m)
        if v:
            violations.append(v)

        violations.extend(_check_hardcoded(m))

        v = _check_obsolete(m)
        if v:
            violations.append(v)

        v = _check_excessive_comments(m)
        if v:
            violations.append(v)

        v = _check_missing_description(m)
        if v:
            violations.append(v)

        v = _check_missing_display_folder(m)
        if v:
            violations.append(v)

        v = _check_filter_full_table(m)
        if v:
            violations.append(v)

        v = _check_unnecessary_iterator(m)
        if v:
            violations.append(v)

        v = _check_nested_iterators(m)
        if v:
            violations.append(v)

        v = _check_complex_measure(m)
        if v:
            violations.append(v)

        v = _check_iferror(m)
        if v:
            violations.append(v)

        v = _check_alias_measure(m)
        if v:
            violations.append(v)

        v = _check_branched_iterators(m)
        if v:
            violations.append(v)

        v = _check_nested_if_chain(m)
        if v:
            violations.append(v)

    # Cross-measure checks (need all measures at once)
    violations.extend(_check_duplicate_measures(measures))

    return violations
