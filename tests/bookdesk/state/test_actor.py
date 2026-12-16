"""Every write carries owner_email: the forwarded address on Databricks, DEVELOPER_EMAIL locally, else nothing."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from bookdesk.app import ForwardedIdentityMiddleware
from bookdesk.dashboards.schedule import ScheduleInput
from bookdesk.state.actor import NoActorError, acting_email
from bookdesk.state.dashboard_store import DashboardStore
from bookdesk.state.db import DuckDbStateDb, fetch_all
from bookdesk.state.migrate import apply_migrations

from .state_dbs import load_fixture

pytestmark = pytest.mark.unit


def test_the_forwarded_address_wins_and_is_lower_cased() -> None:
    from bookdesk.identity import Identity, reset_identity, set_identity

    token = set_identity(Identity(email="Ann.Lee@Bank.example", user="ann", on_behalf_of=True))
    try:
        assert acting_email({"DEVELOPER_EMAIL": "dev@cauchy.io"}) == "ann.lee@bank.example"
    finally:
        reset_identity(token)


def test_locally_the_developer_address_from_env() -> None:
    assert acting_email({"DEVELOPER_EMAIL": " Dev@Cauchy.io "}) == "dev@cauchy.io"
    with pytest.raises(NoActorError, match="DEVELOPER_EMAIL"):
        acting_email({})


def test_inside_databricks_apps_no_header_means_no_write() -> None:
    with pytest.raises(NoActorError, match="X-Forwarded-Email"):
        acting_email({"DATABRICKS_APP_NAME": "book-desk-cauchy", "DEVELOPER_EMAIL": "dev@cauchy.io"})


def test_a_write_through_a_request_carries_the_forwarded_email(tmp_path: Path) -> None:
    """A route that saves a dashboard without naming the actor: the store takes the request's user."""
    db = DuckDbStateDb.open(tmp_path / "state.duckdb")
    apply_migrations(db)
    store = DashboardStore(db)
    app = FastAPI()
    app.add_middleware(ForwardedIdentityMiddleware)

    @app.post("/save")
    def save(request: Request) -> dict[str, str]:
        d = store.create(load_fixture("cauchy_savings_since_rate_cut.json"), "agent")
        run = store.start_run("cauchy", d.dashboard_id, "build", "2026-09")
        store.set_schedule(
            "cauchy",
            d.dashboard_id,
            ScheduleInput(
                frequency="daily", time_of_day="07:00", timezone="Europe/Amsterdam", recipients=["ann@bank.example"]
            ),
        )
        store.share("cauchy", d.dashboard_id, ["bob@bank.example"])
        store.add_message("cauchy", "c-1", "user", {"text": "deposits since the cut"}, d.dashboard_id)
        return {"id": d.dashboard_id, "run": run.run_id}

    client = TestClient(app)
    saved = client.post("/save", headers={"x-forwarded-email": "Ann@Bank.example"}).json()
    owners = set()
    for table in (
        "dashboards",
        "dashboard_versions",
        "dashboard_runs",
        "dashboard_schedules",
        "dashboard_shares",
        "chat_messages",
    ):
        owners |= {r["owner_email"] for r in fetch_all(db, f"SELECT owner_email FROM {table}")}
    assert owners == {"ann@bank.example"}
    assert fetch_all(db, "SELECT triggered_by FROM dashboard_runs WHERE run_id = ?", [saved["run"]]) == [
        {"triggered_by": "ann@bank.example"}
    ]
    db.close()
