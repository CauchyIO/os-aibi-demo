"""
The state databases every store test runs on: DuckDB in memory always, and Postgres when
`BOOKDESK_TEST_POSTGRES` holds a libpq conninfo (a local container, or Lakebase on acc with a
credential from `databricks postgres generate-database-credential`). Each Postgres test gets its own
schema, `verify_cau_2161_<hex>` unless `BOOKDESK_TEST_POSTGRES_SCHEMA` names another prefix, dropped
afterwards. Without the variable the Postgres cases skip, so the default run touches no network.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from bookdesk.dashboards.spec import DashboardSpec, parse_spec
from bookdesk.state.db import DuckDbStateDb, StateDb
from bookdesk.state.migrate import apply_migrations
from bookdesk.state.postgres import PostgresStateDb

POSTGRES = os.environ.get("BOOKDESK_TEST_POSTGRES", "")
SCHEMA_PREFIX = os.environ.get("BOOKDESK_TEST_POSTGRES_SCHEMA", "verify_cau_2161")
ENGINES = [
    "duckdb",
    pytest.param("postgres", marks=pytest.mark.skipif(not POSTGRES, reason="BOOKDESK_TEST_POSTGRES is not set")),
]


def open_test_db(engine: str) -> StateDb:
    if engine == "duckdb":
        return DuckDbStateDb.open(":memory:")
    return PostgresStateDb(POSTGRES, schema=f"{SCHEMA_PREFIX}_{uuid.uuid4().hex[:8]}", describe="test postgres")


@pytest.fixture(params=ENGINES)
def state_db(request: pytest.FixtureRequest) -> Iterator[StateDb]:
    db = open_test_db(request.param)
    try:
        apply_migrations(db)
        yield db
    finally:
        if isinstance(db, PostgresStateDb):
            db.drop_schema()
        db.close()


FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "dashboards"


def load_fixture(name: str) -> DashboardSpec:
    """An example specification from tests/fixtures/dashboards/."""
    return parse_spec((FIXTURES / name).read_text(encoding="utf-8"))
