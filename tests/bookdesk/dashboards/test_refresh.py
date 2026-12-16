"""A refresh re-runs every tile as of the run's month and stores one run; a failed tile does not stop the others."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from bookdesk.dashboards.refresh import refresh_dashboard
from bookdesk.state.dashboard_store import DashboardNotFoundError, DashboardStore
from bookdesk.state.db import DuckDbStateDb
from bookdesk.state.migrate import apply_migrations

from .spec_fixtures import load_fixture

pytestmark = pytest.mark.unit

OWNER = "ann@bank.example"


class FakeService:
    """The QueryService seam: answers by query key, refuses one tile, records what it was asked."""

    source = "duckdb"

    def __init__(self, fail: str | None = None) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.fail = fail

    def run_query(self, profile: str, query_key: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self.calls.append((profile, query_key, dict(parameters or {})))
        if query_key == self.fail:
            raise RuntimeError("warehouse said no")
        return [{"customers": 10, "churned": 1, "n": i} for i in range(3)]

    def run_sql(self, profile: str, sql: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self.calls.append((profile, sql, dict(parameters or {})))
        return [{"net_flow": -5.0}]

    def close(self) -> None:
        pass


@pytest.fixture
def store() -> DashboardStore:
    db = DuckDbStateDb.open(":memory:")
    apply_migrations(db)
    return DashboardStore(db)


def clock() -> datetime:
    return datetime(2026, 10, 19, 21, 0, tzinfo=UTC)


def test_every_tile_runs_as_of_the_last_closed_month_and_the_run_is_stored(store: DashboardStore) -> None:
    d = store.create(load_fixture("cauchy_customer_kpis.json"), "agent", actor=OWNER)
    service = FakeService()
    run = refresh_dashboard(store, service, "cauchy", d.dashboard_id, "manual", actor=OWNER, clock=clock)  # type: ignore[arg-type]
    assert (run.status, run.as_of, run.kind, run.triggered_by, run.error) == (
        "succeeded",
        "2026-09",
        "manual",
        OWNER,
        None,
    )
    assert [r["tile_id"] for r in run.results or []] == ["customers", "churned", "savings_flow_kr"]
    sql_call = service.calls[2]
    assert sql_call[0] == "cauchy" and sql_call[2] == {"month_from": "2026-07", "month_to": "2026-09"}
    assert sql_call[1].startswith("SELECT ROUND(AVG(net_flow))")  # the guard kept the tile's own LIMIT
    assert store.runs("cauchy", d.dashboard_id, OWNER)[0].run_id == run.run_id


def test_a_failed_tile_is_named_with_its_error_class_and_the_others_still_run(store: DashboardStore) -> None:
    d = store.create(load_fixture("cauchy_customer_kpis.json"), "agent", actor=OWNER)
    run = refresh_dashboard(store, FakeService(fail="kpi_customers"), "cauchy", d.dashboard_id, "schedule", clock=clock)  # type: ignore[arg-type]
    assert run.status == "partial" and run.error == "2 of 3 tiles failed" and run.triggered_by == "schedule"
    failed = [r for r in run.results or [] if not r["ok"]]
    assert {r["tile_id"] for r in failed} == {"customers", "churned"}
    assert {r["error_class"] for r in failed} == {"RuntimeError"}
    assert [r["ok"] for r in run.results or []][-1] is True


def test_rows_beyond_the_tile_cap_are_cut_and_flagged(store: DashboardStore) -> None:
    spec = load_fixture("cauchy_scam_cases.json")
    capped = spec.model_copy(update={"tiles": [spec.tiles[0].model_copy(update={"max_rows": 2})]})
    d = store.create(capped, "user", actor=OWNER)

    class Many(FakeService):
        def run_query(
            self, profile: str, query_key: str, parameters: dict[str, Any] | None = None
        ) -> list[dict[str, Any]]:
            return [{"loan_id": str(i)} for i in range(5)]

    run = refresh_dashboard(store, Many(), "cauchy", d.dashboard_id, "manual", actor=OWNER, clock=clock)  # type: ignore[arg-type]
    result = (run.results or [])[0]
    assert (len(result["rows"]), result["row_count"], result["truncated"]) == (2, 5, True)


def test_an_sql_tile_with_more_rows_than_it_shows_says_so(store: DashboardStore) -> None:
    spec = load_fixture("cauchy_savings_since_rate_cut.json")
    sql_tile = spec.tiles[1].model_copy(update={"max_rows": 3})
    d = store.create(spec.model_copy(update={"tiles": [spec.tiles[0], sql_tile]}), "agent", actor=OWNER)

    class Rows(FakeService):
        def run_sql(self, profile: str, sql: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
            self.calls.append((profile, sql, dict(parameters or {})))
            return [{"net_flow": float(i)} for i in range(4)]  # what LIMIT 4 (one past the cap) returns

    service = Rows()
    run = refresh_dashboard(store, service, "cauchy", d.dashboard_id, "manual", actor=OWNER, clock=clock)  # type: ignore[arg-type]
    assert service.calls[1][1].endswith("LIMIT 4")  # the tile's own LIMIT 24 cut to one past its cap of three
    result = (run.results or [])[1]
    assert (len(result["rows"]), result["row_count"], result["truncated"]) == (3, 4, True)


def test_a_dashboard_is_refreshed_only_in_its_own_bank(store: DashboardStore) -> None:
    d = store.create(load_fixture("cauchy_customer_kpis.json"), "agent", actor=OWNER)
    with pytest.raises(DashboardNotFoundError):
        refresh_dashboard(store, FakeService(), "other", d.dashboard_id, "schedule", clock=clock)  # type: ignore[arg-type]
