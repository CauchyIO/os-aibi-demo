"""
Dev implementation: one read-only DuckDB file per bank, produced by `src/bankgen/`. Named
parameters `:name` become DuckDB `$name` bindings; nothing is interpolated. Values go on the wire
as the Node driver put them, so the client and the stored findings see the same JSON: integers
and doubles as numbers, dates and timestamps as their plain string form, decimals as strings.
"""

from __future__ import annotations

import datetime as dt
import re
import threading
from collections.abc import Callable, Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from bookdesk.api_types import Row
from bookdesk.data.query_service import QueryError, Source
from bookdesk.data.sql_files import QueryCatalog, SavedQuery, as_catalog, coerce
from bookdesk.profiles import ProfileKey

_PLACEHOLDER = re.compile(r":(\w+)\b")


def scalar(value: object) -> object:
    if isinstance(value, bool | int | float | str) or value is None:
        return value
    if isinstance(value, dt.datetime):
        return str(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return [scalar(v) for v in value]
    return str(value)


def to_rows(cursor: duckdb.DuckDBPyConnection) -> list[Row]:
    columns = [d[0] for d in cursor.description or []]
    return [dict(zip(columns, (scalar(v) for v in record), strict=True)) for record in cursor.fetchall()]


def default_duckdb_paths(out_dir: Path) -> Callable[[ProfileKey], Path]:
    return lambda profile: out_dir / f"{profile}.duckdb"


class DuckDbQueryService:
    source: Source = "duckdb"

    def __init__(self, db_path: Callable[[ProfileKey], Path], queries: QueryCatalog | Mapping[str, SavedQuery]) -> None:
        self._db_path = db_path
        self._queries = as_catalog(queries)
        self._connections: dict[ProfileKey, duckdb.DuckDBPyConnection] = {}
        self._lock = threading.Lock()

    def _connection(self, profile: ProfileKey) -> duckdb.DuckDBPyConnection:
        with self._lock:
            con = self._connections.get(profile)
            if con is None:
                path = self._db_path(profile)
                if not path.is_file():
                    raise QueryError(
                        f"No local data for profile '{profile}' at {path}. "
                        f"Run: cd src/bankgen && uv run bankgen all --profile {profile}"
                    )
                con = duckdb.connect(str(path), read_only=True)
                self._connections[profile] = con
            # a cursor is a private connection to the same file, safe to use from this thread
            return con.cursor()

    def run_query(self, profile: ProfileKey, query_key: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        saved = self._queries.get(profile, query_key)
        if saved is None:
            raise QueryError(f"Unknown query '{query_key}'", query_key)
        given = parameters or {}
        bound: dict[str, Any] = {}
        for p in saved.params:
            value = given.get(p.name, p.default)
            if value is None:
                raise QueryError(f"Missing parameter '{p.name}' for '{query_key}'", query_key)
            bound[p.name] = coerce(value, p.type)
        return self.run_sql(profile, saved.sql, bound)

    def run_sql(self, profile: ProfileKey, sql: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        params = parameters or {}
        duck_sql = _PLACEHOLDER.sub(lambda m: f"${m.group(1)}" if m.group(1) in params else m.group(0), sql)
        cursor = self._connection(profile)
        try:
            cursor.execute(duck_sql, params)
            return to_rows(cursor)
        except duckdb.Error as err:
            raise QueryError(f"DuckDB: {err}") from None
        finally:
            cursor.close()

    def close(self) -> None:
        with self._lock:
            for con in self._connections.values():
                con.close()
            self._connections.clear()
