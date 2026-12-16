"""
The two checks each answer of the Ask comparison carries (CAU-2218), ours and Genie One's alike:

- the number guard (bookdesk/model/guards.py): which figures in the summary are not in the answer's rows;
- the catalog check: which catalogs the answer's SQL reads, and whether any is outside the bank's.

Genie One answers over everything the asking user may read, so its SQL names its tables in full
(`catalog.schema.table`); ours is unqualified and runs in the bank's catalog, which the caller passes as
the default. A table the SQL leaves unqualified with no default is unknown: the check never guesses.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterable, Sequence

from bookdesk.api_types import CatalogCheck, CatalogStatus, NumberGuard, Row
from bookdesk.jsonish import stringify
from bookdesk.model.guards import invented_numbers, numbers_in

_LITERAL = re.compile(r"'(?:[^']|'')*'")
_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
_TOKEN = re.compile(r"`(?:[^`]|``)+`|[A-Za-z_][\w$]*|\.|,|\(|\)|;|\S")
_CTE = re.compile(r"(?:\bwith\b(?:\s+recursive\b)?|,)\s*(`(?:[^`]|``)+`|[A-Za-z_]\w*)\s*(?:\([^)]*\)\s*)?as\s*\(", re.I)
_MARKDOWN_LINK = re.compile(r"\]\([^)]*\)")
_URL = re.compile(r"https?://\S+")
_TABLE_LINE = re.compile(r"^\s*\|.*\|\s*$", re.M)
_FROM_FUNCTIONS = {"extract", "trim", "substring", "substr", "overlay", "position", "date_part"}
_ENDS_FROM = {
    "where", "group", "order", "having", "limit", "qualify", "window", "union", "intersect", "except",
    "on", "using", "join", "inner", "left", "right", "full", "cross", "natural", "lateral", "pivot", "unpivot",
    "select", "tablesample", "minus",
}  # fmt: skip


def _ident(token: str) -> str:
    return token[1:-1].replace("``", "`") if token.startswith("`") else token


def _is_ident(token: str) -> bool:
    return token.startswith("`") or bool(re.match(r"[A-Za-z_]", token))


def table_references(sql: str) -> list[list[str]]:
    """Every table after FROM or JOIN (and each one of a comma list after FROM), as its name parts; never a
    CTE's name, a subquery or a table function."""
    text = _COMMENT.sub(" ", _LITERAL.sub("''", sql))
    ctes = {_ident(m.group(1)).lower() for m in _CTE.finditer(text)}
    tokens = _TOKEN.findall(text)
    # the function whose parentheses hold each token: FROM inside EXTRACT(MONTH FROM d) names no table
    inside: list[str | None] = []
    stack: list[str | None] = []
    for k, token in enumerate(tokens):
        inside.append(stack[-1] if stack else None)
        if token == "(":
            stack.append(tokens[k - 1].lower() if k > 0 else None)
        elif token == ")" and stack:
            stack.pop()
    refs: list[list[str]] = []
    i = 0
    while i < len(tokens):
        word = tokens[i].lower()
        if word not in ("from", "join") or inside[i] in _FROM_FUNCTIONS:
            i += 1
            continue
        i += 1
        while i < len(tokens):
            if not _is_ident(tokens[i]):
                break  # a subquery or anything else: not a named table
            parts = [_ident(tokens[i])]
            i += 1
            while i + 1 < len(tokens) and tokens[i] == "." and _is_ident(tokens[i + 1]):
                parts.append(_ident(tokens[i + 1]))
                i += 2
            if i < len(tokens) and tokens[i] == "(":
                break  # a table function, read_files(...) and the like
            if not (len(parts) == 1 and parts[0].lower() in ctes):
                refs.append(parts)
            # an alias, with or without AS
            if i < len(tokens) and tokens[i].lower() == "as":
                i += 1
            if i < len(tokens) and _is_ident(tokens[i]) and tokens[i].lower() not in _ENDS_FROM:
                i += 1
            if word == "from" and i < len(tokens) and tokens[i] == ",":
                i += 1
                continue
            break
    return refs


def catalog_check(sqls: Iterable[str], bank_catalog: str, default_catalog: str | None = None) -> CatalogCheck:
    """Which catalogs the SQL reads: `inside` when every table is in the bank's catalog, `outside` when any is in
    another (named in `outside`), `unknown` when there is no SQL, no table, or a table whose catalog it cannot tell."""
    bank = bank_catalog.lower()
    seen: list[str] = []
    unresolved: list[str] = []
    for sql in sqls:
        for parts in table_references(sql):
            if len(parts) >= 3:
                catalog = parts[-3].lower()
            elif default_catalog:
                catalog = default_catalog.lower()
            else:
                unresolved.append(".".join(parts))
                continue
            if catalog not in seen:
                seen.append(catalog)
    outside = [c for c in seen if c != bank]
    status: CatalogStatus
    if outside:
        status = "outside"
    elif unresolved or not seen:
        status = "unknown"
    else:
        status = "inside"
    return CatalogCheck(status=status, bank_catalog=bank_catalog, catalogs=seen, outside=outside, unresolved=unresolved)


def guard_text(summary: str) -> str:
    """The summary as the number guard reads it: link targets and bare URLs out (a Genie One answer links back
    into the workspace, and an id in a URL is not a figure), and a markdown table's lines out (its cells are the
    answer's rows, which the guard checks against, CAU-2219)."""
    return _URL.sub(" ", _MARKDOWN_LINK.sub("] ", _TABLE_LINE.sub(" ", summary)))


# what a figure's next word scales it by: a share as a percentage, an amount in thousands, millions or billions
_SCALES: tuple[tuple[re.Pattern[str], float], ...] = (
    (re.compile(r"^\s?%"), 0.01),
    (re.compile(r"^\s?(?:k\b|K\b|thousand|dzd\b)"), 1e3),
    (re.compile(r"^\s?(?:M\b|mln\b|mn\b|million|miljoen)"), 1e6),
    (re.compile(r"^\s?(?:B\b|bn\b|mld\b|billion|miljard)"), 1e9),
)


def _readings(raw: str) -> list[tuple[float, int]]:
    """The values a written figure can stand for, each with its decimals: `8.087.805` and `8,1` (Dutch), `1,633,754,762`
    and `41.3` (English); a single separator followed by three digits may be either."""
    readings: list[tuple[float, int]] = []
    for thousands, decimal in ((",", "."), (".", ",")):
        parts = raw.split(decimal)
        if len(parts) > 2:
            continue
        whole = parts[0]
        groups = whole.split(thousands)
        if len(groups) > 1 and not all(len(g) == 3 for g in groups[1:]):
            continue
        digits = whole.replace(thousands, "")
        fraction = parts[1] if len(parts) == 2 else ""
        if not digits.isdigit() or (fraction and not fraction.isdigit()):
            continue
        readings.append((float(f"{digits}.{fraction}" if fraction else digits), len(fraction)))
    return readings


def _numbers(rows: Sequence[Sequence[Row]]) -> list[float]:
    found: list[float] = []
    for row_set in rows:
        found.append(float(len(row_set)))
        for row in row_set:
            for value in row.values():
                if isinstance(value, int | float) and not isinstance(value, bool):
                    found.append(float(value))
                elif isinstance(value, str):
                    with contextlib.suppress(ValueError):
                        found.append(float(value))
    return found


def _rounds_to(raw: str, after: str, values: Sequence[float]) -> bool:
    """A figure is in the rows when a value rounds to it at the precision it is written with, read in its unit (`41.3%`
    of a 0.41304 share, `$674.8M` of 674,812,455, `€ 8,1 mln.` of 8.087.805) or as the row already holds it (a 41.304
    percentage, 674.81 in millions); a figure with a unit may so match a bare value with its digits (OA-225)."""
    scales = [*(scale for pattern, scale in _SCALES if pattern.match(after)), 1.0]
    for figure, decimals in _readings(raw):
        tolerance = 0.5 * 10**-decimals + 1e-9
        for scale in scales:
            if any(abs(abs(v) / scale - figure) <= tolerance for v in values):
                return True
    return False


def number_guard(summary: str, row_sets: Sequence[Sequence[Row]], page: str | None = None) -> NumberGuard:
    """Every figure of the summary that is in none of the rows (nor their counts): the guard Ask's own summary passes
    before it is shown, applied here after the fact. For the comparison both sides are judged alike (CAU-2219): a figure
    written as a rounding of a row's value in its unit counts as in the rows, and one the page it was asked on shows
    (`page`, the context's line) is listed apart, as from the page, and does not fail it."""
    facts = " ".join(f"{stringify(list(rows))} {len(rows)}" for rows in row_sets)
    text = guard_text(summary)
    values = _numbers(row_sets)
    page_numbers = numbers_in(page) if page else set()
    invented: list[str] = []
    from_page: list[str] = []
    for raw in dict.fromkeys(invented_numbers(text, facts)):
        after = text[text.find(raw) + len(raw) :][:12]
        if _rounds_to(raw, after, values):
            continue
        compact = re.sub(r"[.,\s]", "", raw)
        (from_page if compact in page_numbers else invented).append(raw)  # whole figures of the page only
    return NumberGuard(passed=not invented, invented=invented, from_page=from_page)
