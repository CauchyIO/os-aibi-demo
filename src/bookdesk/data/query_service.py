"""
The one seam between the app and its data. In dev it is DuckDB over the generated files; on
Databricks it is the SQL warehouse through statement execution. Everything above this interface
is identical in both worlds.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol

from bookdesk.api_types import Row
from bookdesk.profiles import ProfileKey

Source = Literal["duckdb", "databricks"]


class QueryError(Exception):
    def __init__(self, message: str, query_key: str | None = None) -> None:
        super().__init__(message)
        self.query_key = query_key


class QueryService(Protocol):
    @property
    def source(self) -> Source: ...

    def run_query(self, profile: ProfileKey, query_key: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        """Run a saved query of the bank (config/queries/<key>.sql or its folder's queries/) with named parameters."""
        ...

    def run_sql(self, profile: ProfileKey, sql: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        """Run ad-hoc SQL; only the Ask provider and the agents use this, never the client."""
        ...

    def close(self) -> None: ...
