import datetime as dt
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from bookdesk.data import DuckDbQueryService, QueryError, parse_query
from bookdesk.data.duckdb_query_service import scalar

pytestmark = pytest.mark.unit


def test_values_go_on_the_wire_as_the_node_driver_put_them() -> None:
    assert scalar(dt.date(2026, 5, 22)) == "2026-05-22"
    assert scalar(dt.datetime(2025, 7, 6, 10, 19, 30)) == "2025-07-06 10:19:30"
    assert scalar(Decimal("100.50")) == "100.50"
    assert scalar(7) == 7 and scalar(2.5) == 2.5 and scalar(True) is True and scalar(None) is None


def test_binds_named_parameters_and_reports_missing_ones(tmp_path: Path) -> None:
    db = tmp_path / "x.duckdb"
    con = duckdb.connect(str(db))
    con.execute(
        "CREATE TABLE t AS SELECT * FROM "
        "(VALUES (1, 'a', DATE '2026-01-02'), (2, 'b', DATE '2026-01-03')) v(id, name, d)"
    )
    con.close()
    queries = {
        "by_id": parse_query(
            "by_id", "-- @param id INT\n-- @param lim INT = 5\nSELECT id, name, d FROM t WHERE id = :id LIMIT :lim"
        )
    }
    paths = {"cauchy": db}
    service = DuckDbQueryService(lambda profile: paths.get(profile, tmp_path / "missing.duckdb"), queries)
    try:
        assert service.run_query("cauchy", "by_id", {"id": "2"}) == [{"id": 2, "name": "b", "d": "2026-01-03"}]
        with pytest.raises(QueryError, match="Missing parameter 'id'"):
            service.run_query("cauchy", "by_id", {})
        with pytest.raises(QueryError, match="Unknown query"):
            service.run_query("cauchy", "nope", {})
        with pytest.raises(QueryError, match="No local data for profile 'towne'"):
            service.run_sql("towne", "SELECT 1")
    finally:
        service.close()
