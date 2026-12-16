"""
Databricks implementation: the same saved queries on a serverless SQL warehouse through the
statement execution API, which takes the `:name` markers as they are. The tables are unqualified
(`config/queries/README.md`); the statement's catalog and schema resolve them, one pair per bank
(`book_desk_<bank>.<bank>` on acc). Queries run as the signed-in user when the request carried an
on-behalf-of token (`x-forwarded-access-token`, kept in `user_token` by the app for the request:
`user_api_scopes` `sql` on the app), and as the app's service principal otherwise (a job, the
scheduler). The token is handed to the SDK client and to nothing else: no log, no error text.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from bookdesk.api_types import Row
from bookdesk.data.query_service import QueryError, Source
from bookdesk.data.sql_files import QueryCatalog, SavedQuery, as_catalog, coerce
from bookdesk.profiles import ProfileKey

if TYPE_CHECKING:
    from databricks.sdk import WorkspaceClient

# the signed-in user's token for the current request, when the platform forwarded one
user_token: ContextVar[str | None] = ContextVar("user_token", default=None)

_PARAM_TYPES = {
    "INT": "INT",
    "BIGINT": "BIGINT",
    "SMALLINT": "SMALLINT",
    "TINYINT": "TINYINT",
    "DOUBLE": "DOUBLE",
    "FLOAT": "FLOAT",
    "DECIMAL": "DECIMAL",
    "NUMERIC": "DECIMAL",
    "BOOLEAN": "BOOLEAN",
    "DATE": "DATE",
    "TIMESTAMP": "TIMESTAMP",
}


def _typed(value: str | None, type_name: str | None) -> object:
    if value is None:
        return None
    t = (type_name or "STRING").upper()
    if t in ("INT", "LONG", "SHORT", "BYTE", "BIGINT", "SMALLINT", "TINYINT"):
        return int(value)
    if t in ("DOUBLE", "FLOAT"):
        return float(value)
    if t == "BOOLEAN":
        return value.lower() == "true"
    return value


def _redact(text: str, token: str | None) -> str:
    """An error message without the token, should an SDK error ever echo a header."""
    return text.replace(token, "<token>") if token else text


class WarehouseQueryService:
    source: Source = "databricks"

    def __init__(
        self,
        warehouse_id: str,
        catalogs: dict[ProfileKey, str],
        queries: QueryCatalog | Mapping[str, SavedQuery],
        schemas: dict[ProfileKey, str] | None = None,
        client: WorkspaceClient | None = None,
    ) -> None:
        self._warehouse_id = warehouse_id
        self._catalogs = catalogs
        self._schemas = schemas or {profile: str(profile) for profile in catalogs}
        self._queries = as_catalog(queries)
        self._client = client

    @property
    def warehouse_id(self) -> str:
        return self._warehouse_id

    def location(self, profile: ProfileKey) -> tuple[str, str]:
        """The catalog and schema a bank's queries resolve against."""
        return self._catalogs[profile], self._schemas[profile]

    def _service_principal(self) -> WorkspaceClient:
        if self._client is None:
            from databricks.sdk import WorkspaceClient

            self._client = WorkspaceClient()
        return self._client

    def _workspace(self) -> WorkspaceClient:
        """The user's client when their token was forwarded, the app's own otherwise."""
        token = user_token.get()
        if token:
            from databricks.sdk import WorkspaceClient

            return WorkspaceClient(host=self._service_principal().config.host, token=token, auth_type="pat")
        return self._service_principal()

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
            bound[p.name] = (coerce(value, p.type), _PARAM_TYPES.get(p.type, "STRING"))
        return self._execute(profile, saved.sql, bound)

    def run_sql(self, profile: ProfileKey, sql: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        return self._execute(profile, sql, {k: (v, None) for k, v in (parameters or {}).items()})

    def _execute(self, profile: ProfileKey, sql: str, params: dict[str, tuple[object, str | None]]) -> list[Row]:
        from databricks.sdk.service.sql import (
            Disposition,
            Format,
            StatementParameterListItem,
            StatementState,
        )

        token = user_token.get()
        catalog, schema = self.location(profile)
        w = self._workspace()
        statement_params = [
            StatementParameterListItem(name=name, value=str(value), type=type_name)
            for name, (value, type_name) in params.items()
        ]
        try:
            response = w.statement_execution.execute_statement(
                statement=sql,
                warehouse_id=self._warehouse_id,
                catalog=catalog,
                schema=schema,
                parameters=statement_params,
                disposition=Disposition.INLINE,
                format=Format.JSON_ARRAY,
                wait_timeout="50s",
            )
            while response.status and response.status.state in (StatementState.PENDING, StatementState.RUNNING):
                time.sleep(1)
                if response.statement_id:
                    response = w.statement_execution.get_statement(response.statement_id)
        except Exception as err:
            raise QueryError(f"Warehouse: {type(err).__name__}: {_redact(str(err), token)}") from None
        if response.status and response.status.state != StatementState.SUCCEEDED:
            message = response.status.error.message if response.status.error and response.status.error.message else ""
            raise QueryError(f"Warehouse: statement {response.status.state}: {_redact(message, token)}".strip())
        columns = response.manifest.schema.columns if response.manifest and response.manifest.schema else None
        names = [c.name or "" for c in columns or []]
        types = [c.type_name.value if c.type_name else None for c in columns or []]
        data = response.result.data_array if response.result and response.result.data_array else []
        return [
            {name: _typed(value, type_name) for name, type_name, value in zip(names, types, record, strict=False)}
            for record in data
        ]

    def close(self) -> None:
        self._client = None
