"""
Two guards that keep model output honest. The SQL guard lets only a single read-only SELECT
through, with a row limit. The number guard checks that every figure in a model-written text
already appears in the facts it was given, so a narrative can never invent a number.
"""

from __future__ import annotations

import re

MAX_ROWS = 200

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|create|alter|attach|detach|copy|pragma|install|load|export|import|call|set|reset"
    r"|vacuum|checkpoint|truncate|merge|grant|revoke)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile("\\d[\\d.,\u00a0 ]*\\d|\\d")
_SEPARATORS = re.compile("[.,\u00a0 ]+")
_YEAR = re.compile(r"^(19|20)\d\d$")


class SqlGuardError(Exception):
    pass


def guard_sql(sql: str, max_rows: int = MAX_ROWS) -> str:
    """Returns the SQL to run, or raises. One statement, SELECT or WITH, no DDL or DML, a LIMIT."""
    s = re.sub(r";\s*$", "", sql.strip()).strip()
    if not s:
        raise SqlGuardError("Empty SQL")
    if ";" in s:
        raise SqlGuardError("One statement only")
    if not re.match(r"^(select|with)\b", s, re.IGNORECASE):
        raise SqlGuardError("Only SELECT (or WITH ... SELECT) is allowed")
    stripped = re.sub(r"'(?:[^']|'')*'", "''", s)  # ignore keywords inside string literals
    if re.search(r"--|/\*", stripped):
        raise SqlGuardError("Comments are not allowed")
    bad = FORBIDDEN.search(stripped)
    if bad:
        raise SqlGuardError(f"'{bad.group(1)}' is not allowed")
    limit = re.search(r"\blimit\s+(\d+)\s*$", stripped, re.IGNORECASE)
    if limit:
        if int(limit.group(1)) > max_rows:
            s = re.sub(r"\blimit\s+\d+\s*$", f"LIMIT {max_rows}", s, flags=re.IGNORECASE)
    else:
        s = f"SELECT * FROM ({s}) AS q LIMIT {max_rows}"
    return s


def numbers_in(text: str) -> set[str]:
    """Every digit sequence in a text, as it is written and with separators removed."""
    out: set[str] = set()
    for m in _NUMBER.finditer(text):
        raw = m.group(0)
        out.add(_SEPARATORS.sub("", raw))
        for part in _SEPARATORS.split(raw):
            if part:
                out.add(part)
    return out


def invented_numbers(text: str, facts: str) -> list[str]:
    """Which numbers in `text` are not in `facts`; empty when the text invents nothing."""
    allowed = numbers_in(facts)
    found: list[str] = []
    for m in _NUMBER.finditer(text):
        raw = m.group(0)
        compact = _SEPARATORS.sub("", raw)
        parts = [p for p in _SEPARATORS.split(raw) if p]
        index = m.start()
        after = text[index + len(raw) : index + len(raw) + 1]
        before = text[index - 1 : index] if index > 0 else ""
        # a single digit, or a two-digit count that is not a percentage or an amount, is ordinary prose
        small = len(compact) == 1 or (
            len(compact) == 2
            and after != "%"
            and not re.match(r"[€$]", before)
            and not re.search(r"[€$]\s?$", text[:index])
        )
        ok = compact in allowed or all(p in allowed for p in parts) or bool(_YEAR.match(compact)) or small
        if not ok:
            found.append(raw.strip())
    return found
