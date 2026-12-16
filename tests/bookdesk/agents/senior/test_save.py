"""A build is kept for its owner with its first run as a build run, and the build's cost on that run."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from bookdesk.agents.senior import save_build
from bookdesk.state.dashboard_store import DashboardStore
from bookdesk.state.db import DuckDbStateDb
from bookdesk.state.migrate import apply_migrations

from .fakes import ReplayModel, RuleService, analyst, book_rule, turn
from .test_analyst import flow_rule, proposal, tile

pytestmark = pytest.mark.unit

OWNER = "ann@bank.example"


def test_save_build_creates_the_dashboard_runs_it_and_records_the_cost() -> None:
    db = DuckDbStateDb.open(":memory:")
    apply_migrations(db)
    store = DashboardStore(db, clock=lambda: datetime(2026, 10, 20, 7, tzinfo=UTC))
    service = RuleService(book_rule, flow_rule)
    clock = datetime(2026, 10, 20, 7, tzinfo=UTC)
    first: Any = turn(("propose_dashboard", proposal("Savings flow", [tile("Savings kept leaving")])), input_tokens=900)
    result = analyst(service, ReplayModel([first]), clock).build(bank="cauchy", owner=OWNER, question="How is savings?")

    dashboard, run = save_build(store, service, result, actor=OWNER)
    assert dashboard.owner_email == OWNER and dashboard.current_version == 1
    assert store.versions("cauchy", dashboard.dashboard_id, OWNER)[0].written_by == "agent"
    assert run.kind == "build" and run.status == "succeeded" and run.as_of == "2026-09"
    assert (run.model, run.input_tokens, run.output_tokens) == ("fake-model", 900, 100)

    again: Any = turn(("propose_dashboard", proposal("Savings flow", [tile("Savings still leaves")])))
    edited = analyst(service, ReplayModel([again]), clock).build(
        bank="cauchy", owner=OWNER, question="Retitle it", previous=result.spec
    )
    dashboard, run = save_build(store, service, edited, actor=OWNER, dashboard_id=dashboard.dashboard_id)
    assert dashboard.current_version == 2 and run.version == 2
