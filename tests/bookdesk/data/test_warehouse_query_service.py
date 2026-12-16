"""
The warehouse driver over a fake SDK: which client runs a statement (the app's own, or one built
from the forwarded token), where a bank's queries resolve, how parameters are typed, and that an
error never carries the token.
"""

from dataclasses import dataclass, field
from typing import Any

import pytest
from databricks.sdk.service.sql import StatementState

from bookdesk.app import create_query_service, warehouse_locations
from bookdesk.data import QueryError, WarehouseQueryService, parse_query, user_token
from bookdesk.data.duckdb_query_service import DuckDbQueryService

pytestmark = pytest.mark.unit


@dataclass
class _Status:
    state: StatementState
    error: Any = None


@dataclass
class _Column:
    name: str
    type_name: Any


@dataclass
class _Response:
    status: _Status
    statement_id: str = "s1"
    manifest: Any = None
    result: Any = None


class _Statements:
    def __init__(self, response: _Response | None = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def execute_statement(self, **kwargs: Any) -> _Response:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        assert self.response is not None
        return self.response


@dataclass
class _Config:
    host: str = "https://adb-1.azuredatabricks.net"


@dataclass
class _FakeWorkspace:
    statement_execution: _Statements
    config: _Config = field(default_factory=_Config)
    token: str | None = None


class _Enum:
    def __init__(self, value: str) -> None:
        self.value = value


def _ok(columns: list[tuple[str, str]], rows: list[list[str | None]]) -> _Response:
    manifest = type("M", (), {"schema": type("S", (), {"columns": [_Column(n, _Enum(t)) for n, t in columns]})()})()
    result = type("R", (), {"data_array": rows})()
    return _Response(status=_Status(StatementState.SUCCEEDED), manifest=manifest, result=result)


QUERIES = {
    "kpi": parse_query(
        "kpi", "-- @param as_of STRING = 2026-09\n-- @param top INT = 5\nSELECT 1 AS n WHERE :as_of = :as_of LIMIT :top"
    )
}


def _service(statements: _Statements) -> WarehouseQueryService:
    sp = _FakeWorkspace(statements)
    return WarehouseQueryService("wh-1", {"cauchy": "book_desk_cauchy", "other": "book_desk_other"}, QUERIES, client=sp)  # type: ignore[arg-type]


def test_runs_as_the_service_principal_without_a_token_in_the_banks_catalog_and_schema() -> None:
    statements = _Statements(
        _ok([("n", "INT"), ("label", "STRING"), ("share", "DOUBLE")], [["1", "a", "0.5"], ["2", None, None]])
    )
    service = _service(statements)
    rows = service.run_query("other", "kpi", {"top": "3"})
    assert rows == [{"n": 1, "label": "a", "share": 0.5}, {"n": 2, "label": None, "share": None}]
    call = statements.calls[0]
    assert (call["catalog"], call["schema"], call["warehouse_id"]) == ("book_desk_other", "other", "wh-1")
    assert [(p.name, p.value, p.type) for p in call["parameters"]] == [
        ("as_of", "2026-09", "STRING"),
        ("top", "3", "INT"),
    ]
    assert service.location("cauchy") == ("book_desk_cauchy", "cauchy") and service.source == "databricks"


def test_runs_as_the_user_when_the_request_forwarded_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    statements = _Statements(_ok([("n", "INT")], [["1"]]))
    built: list[_FakeWorkspace] = []
    service = _service(statements)

    class _UserWorkspace(_FakeWorkspace):
        def __init__(self, host: str, token: str, auth_type: str) -> None:
            super().__init__(statements, _Config(host), token)
            assert auth_type == "pat"
            built.append(self)

    import databricks.sdk

    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", _UserWorkspace)
    reset = user_token.set("tok-user")
    try:
        assert service.run_sql("cauchy", "SELECT 1 AS n") == [{"n": 1}]
    finally:
        user_token.reset(reset)
    assert (
        len(built) == 1 and built[0].token == "tok-user" and built[0].config.host == "https://adb-1.azuredatabricks.net"
    )
    # and the next request without a token is the service principal's again
    assert service.run_sql("cauchy", "SELECT 1 AS n") == [{"n": 1}]
    assert len(built) == 1


def test_errors_name_the_failure_and_never_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    statements = _Statements(error=PermissionError("denied for bearer tok-user"))
    service = _service(statements)

    class _UserWorkspace(_FakeWorkspace):
        def __init__(self, host: str, token: str, auth_type: str) -> None:
            super().__init__(statements, _Config(host), token)

    import databricks.sdk

    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", _UserWorkspace)
    reset = user_token.set("tok-user")
    try:
        with pytest.raises(QueryError) as err:
            service.run_sql("cauchy", "SELECT 1")
    finally:
        user_token.reset(reset)
    assert "PermissionError" in str(err.value) and "tok-user" not in str(err.value)
    failed = _Statements(_Response(status=_Status(StatementState.FAILED, type("E", (), {"message": "boom"})())))
    with pytest.raises(QueryError, match=r"statement StatementState\.FAILED: boom"):
        _service(failed).run_sql("cauchy", "SELECT 1")
    with pytest.raises(QueryError, match="Unknown query"):
        _service(failed).run_query("cauchy", "nope")
    with pytest.raises(QueryError, match="Missing parameter"):
        _service(failed).run_query("cauchy", "kpi", {"as_of": None})


def test_the_app_picks_the_warehouse_when_the_platform_bound_one(tmp_path: Any) -> None:
    assert isinstance(create_query_service(QUERIES, tmp_path, {}), DuckDbQueryService)
    service = create_query_service(QUERIES, tmp_path, {"DATABRICKS_WAREHOUSE_ID": "13ee27ac339ceda7"})
    assert isinstance(service, WarehouseQueryService) and service.warehouse_id == "13ee27ac339ceda7"
    assert service.location("cauchy") == ("book_desk_cauchy", "cauchy")
    catalogs, schemas = warehouse_locations({"BOOK_DESK_CATALOG_CAUCHY": "sandbox_cauchy"})
    assert catalogs == {"cauchy": "sandbox_cauchy"}
    assert schemas == {"cauchy": "cauchy"}
    catalogs, schemas = warehouse_locations({"BOOK_DESK_SCHEMA_CAUCHY": "book"})
    assert catalogs == {"cauchy": "book_desk_cauchy"}
    assert schemas == {"cauchy": "book"}
