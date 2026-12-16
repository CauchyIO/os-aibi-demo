"""
What a model reads about the bank's schema before it writes SQL (CAU-2185): every table and view with its
comment, and every column with its type and comment, as `information_schema` holds them. The comments are the
data dictionary the generator writes into each DuckDB file and the publish writes to Unity Catalog
(`src/bankgen/dictionary.py`), so the laptop and the warehouse give the model the same text.

One statement reads it through the query seam. The comment columns are named differently by the two engines
(DuckDB's `information_schema` says `table_comment` and `column_comment`, Databricks SQL's says `comment`), so
the statement takes the service's `source`. `schema_text` renders it within a character cap: the full comments
when they fit, else each comment cut to its first sentences within a shorter limit, step by step, down to names
and types alone.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from bookdesk.api_types import Row
from bookdesk.data.query_service import QueryService, Source
from bookdesk.profiles import ProfileKey

# the comment limits tried in turn, (table, column) characters; None keeps the whole comment
NOTE_LIMITS: tuple[tuple[int | None, int | None], ...] = (
    (None, None),
    (400, 160),
    (300, 100),
    (240, 60),
    (240, 0),
    (0, 0),
)


@dataclass(frozen=True)
class SchemaColumn:
    name: str
    type: str
    comment: str = ""


@dataclass(frozen=True)
class SchemaTable:
    name: str
    comment: str
    columns: tuple[SchemaColumn, ...]


def schema_statement(source: Source) -> str:
    """The columns of the current schema (DuckDB's `main`, the bank's schema on the warehouse) with their table's
    comment and their own, in table and column order."""
    duckdb = source == "duckdb"
    table_comment, column_comment = ("table_comment", "column_comment") if duckdb else ("comment", "comment")
    return (
        f"SELECT c.table_name, c.column_name, c.data_type, c.{column_comment} AS column_comment, "
        f"t.{table_comment} AS table_comment FROM information_schema.columns AS c "
        "JOIN information_schema.tables AS t ON t.table_catalog = c.table_catalog "
        "AND t.table_schema = c.table_schema AND t.table_name = c.table_name "
        "WHERE c.table_schema = current_schema() ORDER BY c.table_name, c.ordinal_position"
    )


def schema_tables(rows: Iterable[Row]) -> dict[str, SchemaTable]:
    """The statement's rows as tables; a missing or null comment reads as no comment."""
    names: dict[str, str] = {}
    columns: dict[str, list[SchemaColumn]] = {}
    for r in rows:
        table = str(r["table_name"])
        names.setdefault(table, str(r.get("table_comment") or ""))
        columns.setdefault(table, []).append(
            SchemaColumn(str(r["column_name"]), str(r["data_type"]).lower(), str(r.get("column_comment") or ""))
        )
    return {t: SchemaTable(t, names[t], tuple(cols)) for t, cols in columns.items()}


def read_schema(service: QueryService, profile: ProfileKey) -> dict[str, SchemaTable]:
    return schema_tables(service.run_sql(profile, schema_statement(service.source)))


def brief(text: str, limit: int | None) -> str:
    """The text, or its first sentences within `limit` characters, else its first words and an ellipsis."""
    text = " ".join(text.split())
    if limit is None or len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    cut = text[: limit + 1]
    end = cut.rfind(". ")
    if end > 0:
        return cut[: end + 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > 0 else cut[:limit]).rstrip(" ,;:") + "…"


def _render(tables: Sequence[SchemaTable], table_limit: int | None, column_limit: int | None) -> str:
    lines: list[str] = []
    for t in tables:
        note = brief(t.comment, table_limit)
        lines.append(f"{t.name}: {note}" if note else f"{t.name}:")
        for c in t.columns:
            cnote = brief(c.comment, column_limit)
            lines.append(f"- {c.name} {c.type}: {cnote}" if cnote else f"- {c.name} {c.type}")
    return "\n".join(lines)


def schema_text(tables: dict[str, SchemaTable], max_chars: int, keep: Iterable[str] | None = None) -> str:
    """The tables (all, or those in `keep`) in name order: a line per table with its comment, a line per column with
    its type and comment; the comments shortened step by step (`NOTE_LIMITS`) until the text fits `max_chars`, and
    names and types alone when nothing else does."""
    wanted = set(keep) if keep is not None else None
    chosen = [tables[name] for name in sorted(tables) if wanted is None or name in wanted]
    text = ""
    for table_limit, column_limit in NOTE_LIMITS:
        text = _render(chosen, table_limit, column_limit)
        if len(text) <= max_chars:
            break
    return text
