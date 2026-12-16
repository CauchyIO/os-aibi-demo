"""The storage seam: driver choice, migrations, transactions, placeholders, the Lakebase credential."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pytest

from bookdesk.state.db import DuckDbStateDb, StateConfigError, StateDb, fetch_all, open_state_db, state_backend
from bookdesk.state.findings_store import SqlFindingsStore
from bookdesk.state.migrate import apply_migrations, load_migrations, require_migrated, split_statements
from bookdesk.state.postgres import LakebaseCredential, PostgresStateDb, to_psycopg

from .state_dbs import POSTGRES, open_test_db, state_db  # noqa: F401

pytestmark = pytest.mark.unit

# docs/research/dashboards-design.md § Tables: every table the seam holds, in both engines
TABLES = {
    "schema_migrations",
    "findings",
    "dashboards",
    "dashboard_versions",
    "dashboard_shares",
    "dashboard_schedules",
    "dashboard_runs",
    "chat_messages",
    "dashboard_builds",  # CAU-2184: the background builds and their status lines
    "dashboard_build_events",
}


def tables_of(db: StateDb) -> set[str]:
    if isinstance(db, PostgresStateDb):
        rows = fetch_all(db, "SELECT table_name FROM information_schema.tables WHERE table_schema = ?", [db.schema])
    else:
        rows = fetch_all(db, "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'")
    return {r["table_name"] for r in rows}


def test_the_migrations_create_every_designed_table_once(state_db: StateDb) -> None:  # noqa: F811
    assert tables_of(state_db) == TABLES
    assert apply_migrations(state_db) == []  # applied by the fixture; a second start changes nothing
    versions = fetch_all(state_db, "SELECT version, name FROM schema_migrations ORDER BY version")
    assert [(r["version"], r["name"]) for r in versions] == [
        (1, "findings"),
        (2, "dashboards"),
        (3, "finding_resolution"),
        (4, "dashboard_builds"),
        (5, "dashboard_build_running_key"),
    ]
    require_migrated(state_db)


def test_a_session_commits_together_or_not_at_all(state_db: StateDb) -> None:  # noqa: F811
    with pytest.raises(RuntimeError), state_db.session() as s:
        s.execute(
            "INSERT INTO dashboard_shares (dashboard_id, grantee, profile, owner_email, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ["d", "*", "cauchy", "o@x.io", "2026-10-19T00:00:00.000Z"],
        )
        raise RuntimeError("halfway")
    assert fetch_all(state_db, "SELECT COUNT(*) AS c FROM dashboard_shares")[0]["c"] == 0


def test_a_dev_file_written_before_the_seam_is_adopted(tmp_path: Path) -> None:
    path = tmp_path / "app-state.duckdb"
    con = duckdb.connect(str(path))  # the table as the pre-seam store created it, without the two late columns
    con.execute(
        "CREATE TABLE findings (finding_id VARCHAR PRIMARY KEY, profile VARCHAR NOT NULL, agent_key VARCHAR NOT NULL, "
        "agent_name VARCHAR NOT NULL, severity VARCHAR NOT NULL, title VARCHAR NOT NULL, explanation VARCHAR NOT NULL, "
        "proposal VARCHAR NOT NULL, evidence_json VARCHAR NOT NULL, rows_json VARCHAR NOT NULL, "
        "query_keys_json VARCHAR NOT NULL, detected_at VARCHAR NOT NULL, as_of_month VARCHAR, status VARCHAR NOT NULL, "
        "report_path VARCHAR)"
    )
    con.execute(
        "INSERT INTO findings VALUES ('f', 'cauchy', 'a', 'A', 'watch', 't', 'e', 'p', '[]', '[]', '[]', "
        "'2026-01-01T00:00:00.000Z', '2026-01', 'new', NULL)"
    )
    con.close()
    db = open_state_db({}, path)
    try:
        rows = fetch_all(db, "SELECT finding_id, authored_by, thread_key FROM findings")
        assert rows == [{"finding_id": "f", "authored_by": None, "thread_key": None}]
        assert tables_of(db) == TABLES
    finally:
        db.close()


def test_a_file_database_opens_per_session_and_keeps_its_rows(tmp_path: Path) -> None:
    db = DuckDbStateDb.open(tmp_path / "nested" / "state.duckdb")
    apply_migrations(db)
    with db.session() as s:
        s.execute("INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)", [99, "x", "now"])
    again = DuckDbStateDb.open(tmp_path / "nested" / "state.duckdb")
    assert {r["version"] for r in fetch_all(again, "SELECT version FROM schema_migrations")} == {1, 2, 3, 4, 5, 99}


def test_require_migrated_refuses_an_empty_database() -> None:
    db = DuckDbStateDb.open(":memory:")
    with pytest.raises(RuntimeError, match="start the app once"):
        require_migrated(db)


def test_migration_files_split_into_statements() -> None:
    assert split_statements("-- c\nCREATE TABLE a (\n  x TEXT\n);\n\nDROP TABLE a;\n") == [
        "CREATE TABLE a (\n  x TEXT\n)",
        "DROP TABLE a",
    ]
    with pytest.raises(ValueError):
        split_statements("SELECT 1")
    assert [m.version for m in load_migrations()] == [1, 2, 3, 4, 5]


def test_placeholders_become_psycopg_ones_outside_literals() -> None:
    assert to_psycopg("SELECT * FROM t WHERE a = ? AND b LIKE 'x?%' AND c = ?") == (
        "SELECT * FROM t WHERE a = %s AND b LIKE 'x?%%' AND c = %s"
    )
    assert to_psycopg("SELECT 'it''s ?' , ?") == "SELECT 'it''s ?' , %s"


def test_the_backend_follows_the_environment() -> None:
    assert state_backend({}) == "duckdb"
    assert state_backend({"PGHOST": "h"}) == "postgres"  # the postgres app resource injected it
    assert state_backend({"PGHOST": "h", "STATE_BACKEND": "duckdb"}) == "duckdb"
    with pytest.raises(StateConfigError):
        state_backend({"STATE_BACKEND": "sqlite"})


def test_postgres_from_env_needs_a_way_to_authenticate() -> None:
    with pytest.raises(StateConfigError, match="PGHOST"):
        PostgresStateDb.from_env({"STATE_BACKEND": "postgres"})
    with pytest.raises(StateConfigError, match="LAKEBASE_ENDPOINT"):
        PostgresStateDb.from_env({"PGHOST": "h", "PGUSER": "sp"})
    lakebase = PostgresStateDb.from_env(
        {
            "PGHOST": "h.database.eastus.azuredatabricks.net",
            "PGDATABASE": "book_desk_cauchy",
            "PGUSER": "sp",
            "LAKEBASE_ENDPOINT": "projects/book-desk/branches/production/endpoints/primary",
        }
    )
    assert lakebase.location == "lakebase h.database.eastus.azuredatabricks.net/book_desk_cauchy (schema bookdesk)"
    assert lakebase._kwargs["sslmode"] == "require" and "password" not in lakebase._kwargs


def test_the_lakebase_credential_is_minted_for_the_endpoint() -> None:
    calls: list[str] = []

    def generate(endpoint: str) -> Any:
        calls.append(endpoint)
        return SimpleNamespace(token="minted")

    client = SimpleNamespace(postgres=SimpleNamespace(generate_database_credential=generate))
    credential = LakebaseCredential("projects/p/branches/production/endpoints/primary", client)
    assert credential() == "minted"
    assert calls == ["projects/p/branches/production/endpoints/primary"]
    empty = SimpleNamespace(postgres=SimpleNamespace(generate_database_credential=lambda endpoint: SimpleNamespace()))
    with pytest.raises(StateConfigError):
        LakebaseCredential("e", empty)()


def test_a_schema_name_is_never_interpolated_unchecked() -> None:
    with pytest.raises(StateConfigError):
        PostgresStateDb("", schema="bookdesk; DROP TABLE x")


@pytest.mark.skipif(
    not os.environ.get("BOOKDESK_TEST_POSTGRES_ROLES"),
    reason="BOOKDESK_TEST_POSTGRES_ROLES is not set (the test creates and drops a login role)",
)
def test_a_reader_role_without_create_on_the_database_connects_and_writes_rows() -> None:
    """A job's own role (USAGE and DML on the schema, no CREATE on the database) uses the store the app migrated."""
    owner = open_test_db("postgres")
    assert isinstance(owner, PostgresStateDb)
    reader = f"verify_cau_2161_reader_{uuid.uuid4().hex[:8]}"
    secret = uuid.uuid4().hex
    try:
        apply_migrations(owner)
        with owner.session() as s:
            database = s.fetch_all("SELECT current_database() AS d")[0]["d"]
            s.execute(f"CREATE ROLE {reader} LOGIN PASSWORD '{secret}'")
            s.execute(f'GRANT CONNECT ON DATABASE "{database}" TO {reader}')
            s.execute(f"GRANT USAGE ON SCHEMA {owner.schema} TO {reader}")
            s.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {owner.schema} TO {reader}")
        job = PostgresStateDb(POSTGRES, connect_kwargs={"user": reader, "password": secret}, schema=owner.schema)
        try:
            require_migrated(job)
            store = SqlFindingsStore(job)
            store.clear("cauchy")
            assert store.list("cauchy") == []
        finally:
            job.close()
    finally:
        with owner.session() as s:
            s.execute(f"DROP OWNED BY {reader}")
            database = s.fetch_all("SELECT current_database() AS d")[0]["d"]
            s.execute(f'REVOKE CONNECT ON DATABASE "{database}" FROM {reader}')
        with owner.session() as s:
            s.execute(f"DROP ROLE IF EXISTS {reader}")
        owner.drop_schema()
        owner.close()
