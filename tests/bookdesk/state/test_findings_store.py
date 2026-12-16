import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from bookdesk.api_types import Finding, FindingEvidence, FindingResolution
from bookdesk.state import SqlFindingsStore
from bookdesk.state.db import StateDb, execute, fetch_all
from bookdesk.state.migrate import MIGRATIONS_DIR, apply_migrations
from bookdesk.state.postgres import PostgresStateDb

from .state_dbs import ENGINES, open_test_db, state_db  # noqa: F401  # over DuckDB and (when configured) Postgres

pytestmark = pytest.mark.unit


def finding(fid: str, title: str = "T") -> Finding:
    return Finding(
        finding_id=fid,
        profile="cauchy",
        agent_key="a",
        agent_name="A",
        severity="watch",
        title=title,
        explanation="e",
        proposal="p",
        evidence=[FindingEvidence(label="l", value="v")],
        rows=[{"x": 1.5, "y": "€ 1.234"}],
        query_keys=["q"],
        detected_at=f"2026-10-19T00:00:0{fid[-1]}.000Z",
        as_of_month="2026-01",
        status="new",
        report_path=None,
        authored_by="rules",
        thread_key="a",
    )


def test_insert_exists_list_status_and_clear(state_db: StateDb) -> None:  # noqa: F811
    store = SqlFindingsStore(state_db)
    store.insert(finding("f-1"))
    store.insert(finding("f-2", "Other"))
    assert store.exists("cauchy", "a", "T", "2026-01")
    assert not store.exists("cauchy", "a", "T", "2026-02")
    listed = store.list("cauchy")
    assert [f.finding_id for f in listed] == ["f-2", "f-1"]
    assert listed[1].rows == [{"x": 1.5, "y": "€ 1.234"}]
    assert store.set_status("f-1", "acknowledged")
    assert not store.set_status("missing", "dismissed")
    got = store.get("f-1")
    assert got is not None and got.status == "acknowledged"
    store.set_report_path("f-1", "reports/f-1.html")
    got = store.get("f-1")
    assert got is not None and got.report_path == "reports/f-1.html"
    store.clear("cauchy")
    assert store.list("cauchy") == []


def test_a_percent_sign_and_a_question_mark_in_a_value_survive(state_db: StateDb) -> None:  # noqa: F811
    store = SqlFindingsStore(state_db)
    store.insert(finding("f-3", "Up 5% since May? Yes"))
    assert store.exists("cauchy", "a", "Up 5% since May? Yes", "2026-01")
    got = store.get("f-3")
    assert got is not None and got.title == "Up 5% since May? Yes"


RESOLUTION = FindingResolution(
    since_month="2026-06",
    as_of_month="2026-06",
    figure=FindingEvidence(label="Net flow per month, Apr 2026 to Jun 2026", value="€ -233.753"),
    evidence=[FindingEvidence(label="Outflow above the six months before, raising the watch", value="0,40%")],
    sentence="Savings outflow eased to € 233.753 a month; 0,40% isn't 5%?",
    resolved_at="2026-10-20T00:00:00.000Z",
)


def test_a_resolution_is_kept_on_its_finding_and_read_back(state_db: StateDb) -> None:  # noqa: F811
    """CAU-2195: the resolution column, on both engines."""
    store = SqlFindingsStore(state_db)
    store.insert(finding("f-1"))
    store.insert(finding("f-2", "Other"))
    assert all(f.resolution is None for f in store.for_agent("cauchy", "a"))
    store.set_resolution("f-1", RESOLUTION)
    got = store.get("f-1")
    assert got is not None and got.resolution == RESOLUTION
    assert [f.finding_id for f in store.for_agent("cauchy", "a") if f.resolution] == ["f-1"]
    assert store.for_agent("cauchy", "other") == []
    store.set_status("f-2", "acknowledged")
    assert [f.finding_id for f in store.for_agent("cauchy", "a")] == ["f-1"]
    assert [f.finding_id for f in store.for_agent("cauchy", "a", "acknowledged")] == ["f-2"]
    # a finding inserted with its resolution keeps it too
    store.insert(finding("f-3").model_copy(update={"resolution": RESOLUTION}))
    again = store.get("f-3")
    assert again is not None and again.resolution == RESOLUTION


@pytest.fixture(params=ENGINES)
def bare_db(request: pytest.FixtureRequest) -> Iterator[StateDb]:
    db = open_test_db(request.param)
    try:
        yield db
    finally:
        if isinstance(db, PostgresStateDb):
            db.drop_schema()
        db.close()


def test_migration_0003_adds_the_column_to_a_store_at_version_2(bare_db: StateDb, tmp_path: Path) -> None:
    """A Lakebase database the deployed app migrated to version 2 takes 0003 at the next start, and its rows
    read as open threads."""
    older = tmp_path / "migrations"
    older.mkdir()
    for name in ("0001_findings.sql", "0002_dashboards.sql"):
        shutil.copy(MIGRATIONS_DIR / name, older / name)
    assert apply_migrations(bare_db, older) == [1, 2]
    execute(
        bare_db,
        "INSERT INTO findings (finding_id, profile, agent_key, agent_name, severity, title, explanation, proposal, "
        "evidence_json, rows_json, query_keys_json, detected_at, as_of_month, status, report_path, authored_by, "
        "thread_key) VALUES ('f', 'cauchy', 'a', 'A', 'act', 't', 'e', 'p', '[]', '[]', '[]', "
        "'2026-10-19T00:00:00.000Z', '2026-01', 'new', NULL, 'rules', 'a')",
    )
    assert apply_migrations(bare_db) == [3, 4, 5]  # 0003, the build table of CAU-2184 and its key (CAU-2203)
    assert apply_migrations(bare_db) == []
    store = SqlFindingsStore(bare_db)
    got = store.get("f")
    assert got is not None and got.resolution is None
    store.set_resolution("f", RESOLUTION)
    raw = fetch_all(bare_db, "SELECT resolution_json FROM findings WHERE finding_id = 'f'")
    assert '"asOfMonth":"2026-06"' in str(raw[0]["resolution_json"])
