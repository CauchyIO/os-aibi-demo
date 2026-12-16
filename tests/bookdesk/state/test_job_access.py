"""The dashboard job's access to the app's state (CAU-2164): the app, owner of schema `bookdesk`, grants the job
principal's role USAGE, SELECT on the dashboards, their versions and the migration ledger, SELECT and UPDATE on
the schedules and full DML on the runs, at every start, idempotently; while the role is absent it grants
nothing and says so. On a real Postgres (`BOOKDESK_TEST_POSTGRES_ROLES`) the role then does the job's whole
round, the run-pruning DELETE included, and nothing more."""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

from bookdesk.adapters.graph_mail import Delivery
from bookdesk.banks import okr_configs
from bookdesk.dashboards.schedule import ScheduleInput
from bookdesk.dashboards.scheduled import run_due_schedules
from bookdesk.state import db as state_db_module
from bookdesk.state.dashboard_store import DashboardStore
from bookdesk.state.db import StateConfigError, open_state_db
from bookdesk.state.job_access import grant_job_access, grant_statements
from bookdesk.state.migrate import apply_migrations, require_migrated
from bookdesk.state.postgres import PostgresStateDb

from ..dashboards.dashboard_fakes import FixedService, RecordedModel, reply
from .state_dbs import POSTGRES, load_fixture, open_test_db

pytestmark = pytest.mark.unit

SENDER = "f6f69c79-3235-4360-a7dc-1401c1e1b4be"


class FakeSession:
    def __init__(self, roles: set[str], statements: list[str]) -> None:
        self.roles = roles
        self.statements = statements

    def execute(self, sql: str, params: Any = ()) -> None:
        self.statements.append(sql)

    def fetch_all(self, sql: str, params: Any = ()) -> list[dict[str, Any]]:
        assert "pg_roles" in sql
        return [{"found": 1}] if next(iter(params)) in self.roles else []


def fake_db(roles: set[str], statements: list[str]) -> PostgresStateDb:
    db = PostgresStateDb("host=nowhere", schema="bookdesk")  # never connects: the session is the fake's

    @contextmanager
    def session() -> Iterator[FakeSession]:
        yield FakeSession(roles, statements)

    db.session = session  # type: ignore[method-assign]
    return db


def test_the_grants_are_the_jobs_tables_and_nothing_else() -> None:
    assert grant_statements("bookdesk", SENDER) == [
        f'GRANT USAGE ON SCHEMA "bookdesk" TO "{SENDER}"',
        f'GRANT SELECT ON TABLE "bookdesk"."dashboards", "bookdesk"."dashboard_versions", '
        f'"bookdesk"."schema_migrations" TO "{SENDER}"',
        f'GRANT SELECT, UPDATE ON TABLE "bookdesk"."dashboard_schedules" TO "{SENDER}"',
        f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE "bookdesk"."dashboard_runs" TO "{SENDER}"',
    ]


def test_granting_twice_issues_the_same_grants_and_an_absent_role_gets_none() -> None:
    statements: list[str] = []
    db = fake_db({SENDER}, statements)
    first = grant_job_access(db, SENDER)
    second = grant_job_access(db, SENDER)
    assert first == second == f"granted {SENDER} the dashboard job's access in schema bookdesk"
    assert statements == grant_statements("bookdesk", SENDER) * 2  # GRANT is idempotent in Postgres
    statements.clear()
    said = grant_job_access(fake_db(set(), statements), SENDER)
    assert statements == [] and said.startswith(f"no Postgres role {SENDER} yet, nothing granted")
    with pytest.raises(StateConfigError, match="application id"):
        grant_job_access(db, 'x"; DROP SCHEMA bookdesk; --')


def test_the_app_grants_after_its_migrations_and_starts_when_the_grant_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    statements: list[str] = []
    db = fake_db({SENDER}, statements)
    monkeypatch.setattr(PostgresStateDb, "from_env", classmethod(lambda cls, env: db))
    monkeypatch.setattr("bookdesk.state.migrate.apply_migrations", lambda d: [])
    env = {"PGHOST": "h", "LAKEBASE_ENDPOINT": "e", "STATE_JOB_PRINCIPAL": SENDER}
    caplog.set_level(logging.INFO, logger=state_db_module.__name__)
    assert open_state_db(env, ":memory:") is db
    assert statements == grant_statements("bookdesk", SENDER)
    assert f"state: granted {SENDER}" in caplog.text
    # a value the bundle did not resolve: logged, and the app still starts
    assert open_state_db({**env, "STATE_JOB_PRINCIPAL": "${var.mail_run_as_application_id}"}, ":memory:") is db
    assert "the dashboard job's grant failed (StateConfigError" in caplog.text
    # no principal, no grant; a reader that does not migrate never grants
    statements.clear()
    open_state_db({"PGHOST": "h", "LAKEBASE_ENDPOINT": "e"}, ":memory:")
    open_state_db(env, ":memory:", migrate=False)
    assert statements == []


@pytest.mark.skipif(
    not (POSTGRES and os.environ.get("BOOKDESK_TEST_POSTGRES_ROLES")),
    reason="BOOKDESK_TEST_POSTGRES and BOOKDESK_TEST_POSTGRES_ROLES are not set (the test creates and drops a role)",
)
def test_on_postgres_the_role_does_the_jobs_round_and_nothing_more() -> None:
    owner = open_test_db("postgres")
    assert isinstance(owner, PostgresStateDb)
    role = str(uuid.uuid4())  # an application id, as the bundle's role is named
    secret = uuid.uuid4().hex

    def clock() -> datetime:
        return datetime(2026, 10, 20, 7, 5, tzinfo=UTC)

    with owner.session() as s:
        database = s.fetch_all("SELECT current_database() AS d")[0]["d"]
    try:
        apply_migrations(owner)
        owners = DashboardStore(owner, clock=lambda: datetime(2026, 10, 20, 6, 0, tzinfo=UTC))
        d = owners.create(load_fixture("cauchy_savings_since_rate_cut.json"), "agent", actor="ann@bank.example")
        rule = ScheduleInput(frequency="daily", time_of_day="09:00", timezone="Europe/Amsterdam", recipients=["a@b.cd"])
        owners.set_schedule("cauchy", d.dashboard_id, rule, actor="ann@bank.example")
        assert grant_job_access(owner, role).startswith("no Postgres role")
        with owner.session() as s:
            s.execute(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{secret}'")
        assert grant_job_access(owner, role) == grant_job_access(owner, role)  # twice: idempotent

        job = PostgresStateDb(POSTGRES, connect_kwargs={"user": role, "password": secret}, schema=owner.schema)
        try:
            require_migrated(job)
            store = DashboardStore(job, clock=clock)
            sent: list[list[str]] = []

            def deliver(subject: str, html: str, to: Sequence[str]) -> Delivery:
                sent.append(list(to))
                return Delivery(sent=True, source="fake", status=202)

            # the job's whole round as the role, under exactly its grants (review round 1: the version read)
            (outcome,) = run_due_schedules(
                store,
                FixedService(),
                "cauchy",
                okr=okr_configs()["cauchy"],
                model=RecordedModel(reply("clean")),
                off_reason="",
                deliver=deliver,
                app_url="https://desk.example",
                clock=clock,
                log=lambda line: None,
            )
            assert outcome.action == "sent" and sent == [["a@b.cd"]], outcome.line
            run = store.run(outcome.run_id or "")
            assert run.sent_at is not None and run.interpretation_authored_by == "claude-sonnet-5-5"
            assert store.due_schedules("cauchy", clock()) == []  # marked: the next run is tomorrow
            with pytest.raises(LookupError):  # the pruning DELETE ran as the role and kept none, this run included
                store.finish_run(run.run_id, "succeeded", [], keep=0)
            assert store.slot_run(d.dashboard_id, "2026-10-20T07:00:00.000Z") is None
            for denied in (
                "INSERT INTO dashboards (dashboard_id, profile, owner_email, title, question, current_version, "
                "created_at, updated_at) VALUES ('x', 'cauchy', 'x', 'x', 'x', 1, 'x', 'x')",
                "SELECT * FROM dashboard_shares",
                "SELECT * FROM chat_messages",
                "DELETE FROM dashboard_schedules",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), job.session() as s:
                    s.execute(denied)
        finally:
            job.close()
    finally:
        with owner.session() as s:
            s.execute(f'DROP OWNED BY "{role}"')
            s.execute(f'REVOKE CONNECT ON DATABASE "{database}" FROM "{role}"')
        with owner.session() as s:
            s.execute(f'DROP ROLE IF EXISTS "{role}"')
        owner.drop_schema()
        owner.close()
