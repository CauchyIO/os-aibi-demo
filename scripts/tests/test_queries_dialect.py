"""The dialect check of CAU-2160: every query under ``config/queries/`` once on DuckDB and once on
the warehouse, with the same parameters, per bank; the rows must be the same.

Integration: needs ``--profile <PROFILE>`` (and the published tables, ``scripts/publish_data.py``)
and runs by hand; without the option every test here is skipped. Parameters are the ``-- @param``
defaults of each file, bound as ``$name`` on DuckDB (what ``server/data/duckdb-query-service.ts``
does) and as named markers through the statement API on the warehouse. Values are normalised by
type before the comparison (the API sends strings; DuckDB sends Python values): integers, floats,
booleans, dates and naive timestamps as ISO strings. A float may differ by one unit in the last
place it is printed with (1 on ``ROUND(SUM(x))``, 0.01 on ``ROUND(x, 2)``): a sum of doubles depends
on the order the engine adds them in, and a rounded sum that lands on a .5 boundary flips with it;
such rows are counted and reported as a warning. The assertion is on the multiset of rows, the
order a warning: ties under ``ORDER BY`` and the NULL order are the engines' own. A query whose
difference is known and justified in ``config/queries/README.md`` reports ``xfail`` through
``KNOWN_DIFFERENCES`` (per query and bank) when it shows and a warning when the tie happens to agree,
until Victor decides on it. The last test compares the six landing figures of
September 2026 per bank and prints them, the stand-in for the apps until they are deployed
(CAU-2159).
"""

from __future__ import annotations

import datetime as dt
import decimal
import os
import re
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import publish_data as publish
import pytest
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementParameterListItem

from bankgen.profiles import PROFILES

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
# A difference listed and justified in config/queries/README.md, per query and bank: the test reports
# xfail when it shows and a warning when the tied rows happen to agree (which of them an engine returns
# moves run to run). Only a tiebreaker in the SQL (Victor's call: it alters the DuckDB result) ends it.
TIES = "the tied rows in the last places are the engine's"
KNOWN_DIFFERENCES = {
    ("candidates_by_partner", "cauchy"): f"ties on `candidates` at LIMIT 30: {TIES}",
    ("interest_only_at_risk", "cauchy"): f"ties on `loan_to_income` (1.1) at LIMIT 100 of 143: {TIES}",
}
APPS = REPO / "src" / "apps"
# the shared queries run on every bank; a bank's own (src/apps/<bank>/queries/) on that bank only
QUERIES = sorted((REPO / "config" / "queries").glob("*.sql")) + sorted(APPS.glob("*/queries/*.sql"))
BANKS = sorted(PROFILES)
AS_OF = "2026-09"  # the window's last month, what the landing page anchors on (the bank's profile.json)
PARAM_LINE = re.compile(r"^--\s*@param\s+(\w+)\s+(\w+)(?:\s*=\s*(.+))?\s*$", re.M)  # server/data/sql-files.ts
Row = tuple[Any, ...]


@pytest.fixture(scope="session")
def warehouse(request: pytest.FixtureRequest) -> tuple[WorkspaceClient, str]:
    profile = request.config.getoption("--profile")
    w = WorkspaceClient(profile=profile)
    warehouse_id, _ = publish.resolve_warehouse(w, request.config.getoption("--warehouse"), os.environ)
    return w, warehouse_id


@pytest.fixture(scope="session", params=BANKS)
def bank(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture(scope="session")
def duck(bank: str) -> Iterator[duckdb.DuckDBPyConnection]:
    db = publish.DEFAULT_OUT / f"{bank}.duckdb"
    if not db.is_file():
        pytest.skip(f"{db} is not there; run `cd src/bankgen && uv run bankgen all --profile {bank}`")
    con = duckdb.connect(str(db), read_only=True)
    yield con
    con.close()


# --- running a query on both engines ----------------------------------------------------------------


def parse(path: Path) -> tuple[str, list[tuple[str, str, str]]]:
    """The SQL and its ``(name, TYPE, default)`` parameters."""
    sql = path.read_text(encoding="utf-8")
    params = [(m.group(1), m.group(2).upper(), (m.group(3) or "").strip()) for m in PARAM_LINE.finditer(sql)]
    for name, _, default in params:
        assert default, f"{path.name}: parameter {name} has no default to run with"
    return sql, params


def on_duckdb(con: duckdb.DuckDBPyConnection, sql: str, params: list[tuple[str, str, str]]) -> list[Row]:
    names = {name for name, _, _ in params}
    duck_sql = re.sub(r":(\w+)\b", lambda m: f"${m.group(1)}" if m.group(1) in names else m.group(0), sql)
    bound = {name: int(default) if kind in ("INT", "BIGINT") else default for name, kind, default in params}
    rows = con.execute(duck_sql, bound).fetchall()
    return [tuple(normalise_local(v) for v in row) for row in rows]


def on_warehouse(
    w: WorkspaceClient, warehouse_id: str, bank: str, sql: str, params: list[tuple[str, str, str]]
) -> list[Row]:
    result = publish.run_sql(
        w,
        warehouse_id,
        sql,
        catalog=publish.catalog_of(bank),
        schema=publish.schema_of(bank),
        parameters=[StatementParameterListItem(name=n, type=k, value=d) for n, k, d in params],
    )
    types = [kind for _, kind in result.columns]
    return [tuple(normalise_remote(v, t) for v, t in zip(row, types, strict=True)) for row in result.rows]


def normalise_local(v: Any) -> Any:
    if isinstance(v, bool) or v is None or isinstance(v, int | str):
        return v
    if isinstance(v, decimal.Decimal | float):
        return float(v)
    if isinstance(v, dt.datetime):
        return v.replace(tzinfo=None).isoformat(timespec="milliseconds")
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v)


def normalise_remote(v: str | None, kind: str) -> Any:
    if v is None:
        return None
    k = kind.upper()
    if k in ("BIGINT", "INT", "SMALLINT", "TINYINT", "LONG", "INTEGER"):
        return int(v)
    if k.startswith(("DOUBLE", "FLOAT", "DECIMAL", "NUMERIC")):
        return float(v)
    if k == "BOOLEAN":
        return v == "true"
    if k == "DATE":
        return dt.date.fromisoformat(v).isoformat()
    if k.startswith("TIMESTAMP"):
        return dt.datetime.fromisoformat(v.rstrip("Z")).replace(tzinfo=None).isoformat(timespec="milliseconds")
    return v


def last_place(x: float) -> float:
    """One unit of the last decimal the value prints with: 1.0 for 627431297.0, 0.01 for 2.87."""
    text = repr(x)
    if "e" in text:  # a very small or very large value prints in exponent form: no tolerance
        return 0.0
    if text.endswith(".0"):
        return 1.0
    return 10.0 ** -len(text.split(".")[1])


def same_cell(a: Any, b: Any) -> tuple[bool, bool]:
    """(equal, only within the last-place tolerance)."""
    if isinstance(a, float) and isinstance(b, float) and not isinstance(a, bool):
        if a == b:
            return True, False
        return abs(a - b) <= max(last_place(a), last_place(b)) + 1e-9, True
    return a == b, False


def same_row(a: Row, b: Row) -> tuple[bool, bool]:
    if len(a) != len(b):
        return False, False
    tolerated = False
    for x, y in zip(a, b, strict=True):
        equal, within = same_cell(x, y)
        if not equal:
            return False, False
        tolerated |= within
    return True, tolerated


def match(local: list[Row], remote: list[Row]) -> tuple[list[Row], list[Row], int, bool]:
    """Rows of one side without a partner on the other, how many partners matched only within the
    tolerance, and whether the order was the same."""
    unmatched = list(remote)
    only_local: list[Row] = []
    tolerated = 0
    for row in local:
        for i, candidate in enumerate(unmatched):
            equal, within = same_row(row, candidate)
            if equal:
                unmatched.pop(i)
                tolerated += within
                break
        else:
            only_local.append(row)
    in_order = len(local) == len(remote) and all(same_row(a, b)[0] for a, b in zip(local, remote, strict=True))
    return only_local, unmatched, tolerated, in_order


def differences(local: list[Row], remote: list[Row], only_local: list[Row], only_remote: list[Row]) -> str:
    lines = [f"{len(local)} rows on DuckDB, {len(remote)} on the warehouse"]
    lines += [f"  only DuckDB:    {row}" for row in only_local[:5]]
    lines += [f"  only warehouse: {row}" for row in only_remote[:5]]
    return "\n".join(lines)


# --- the tests ------------------------------------------------------------------------------------


def owner(query: Path) -> str | None:
    """The bank whose own query this is, or None for a shared one."""
    return query.parent.parent.name if query.parent.parent.parent == APPS else None


def query_file(key: str, bank: str) -> Path:
    shared = REPO / "config" / "queries" / f"{key}.sql"
    return shared if shared.is_file() else APPS / bank / "queries" / f"{key}.sql"


@pytest.mark.parametrize("query", QUERIES, ids=[q.stem for q in QUERIES])
def test_the_query_returns_the_same_rows_on_both_engines(
    query: Path, bank: str, duck: duckdb.DuckDBPyConnection, warehouse: tuple[WorkspaceClient, str]
) -> None:
    if owner(query) not in (None, bank):
        pytest.skip(f"{owner(query)}'s own query")
    sql, params = parse(query)
    local = on_duckdb(duck, sql, params)
    remote = on_warehouse(*warehouse, bank, sql, params)
    only_local, only_remote, tolerated, in_order = match(local, remote)
    known = KNOWN_DIFFERENCES.get((query.stem, bank))
    if only_local or only_remote:
        if known:
            pytest.xfail(f"{query.stem} on {bank}: {known}")
        raise AssertionError(f"{query.stem} on {bank}: {differences(local, remote, only_local, only_remote)}")
    if known:  # a tie that happens to agree this run is not a sign the difference is gone
        warnings.warn(f"{query.stem} on {bank}: the known tie agreed this run", stacklevel=1)
    if tolerated:
        warnings.warn(f"{query.stem} on {bank}: {tolerated} rows differ by one unit in the last place", stacklevel=1)
    if not in_order:
        warnings.warn(f"{query.stem} on {bank}: the same rows in a different order", stacklevel=1)


def landing_figures(rows: dict[str, list[Row]], columns: dict[str, list[str]], bank: str) -> dict[str, Any]:
    """What the landing page (``src/ui/pages/home.tsx`` and the bank's tiles) computes for the window's last month."""

    def records(key: str) -> list[dict[str, Any]]:
        return [dict(zip(columns[key], row, strict=True)) for row in rows[key]]

    kpi = records("kpi_customers")[0]
    deposits = [r for r in records("deposits_by_product_month") if r["month"] == AS_OF]
    loans = [r for r in records("loans_by_product_month") if r["month"] == AS_OF]
    fraud = next((r for r in records("fraud_cases_by_month") if r["month"] == AS_OF), None)
    balance = sum(r["balance"] for r in loans)
    figures: dict[str, Any] = {
        "customers_active": kpi["active"],
        "deposits_at_month": float(round(sum(r["balance"] for r in deposits))),
        "loans_balance": float(round(balance)),
        "loans_past_due_share": round(sum(r["delinquent"] for r in loans) / max(balance, 1), 4),
        "fraud_cases": fraud["cases"] if fraud else 0,
        "fraud_loss": fraud["loss"] if fraud else 0,
    }
    if bank == "cauchy":
        adoption = next((r for r in records("payment_adoption_by_month") if r["month"] == AS_OF), None)
        cohort = [
            r
            for r in records("interest_only_cohort")
            if r["cohort"] == "past pension age at maturity" and r["maturity_period"] != "after 2045"
        ]
        figures["payment_accounts_cumulative"] = adoption["cumulative"] if adoption else 0
        figures["interest_only_exposure_past_aow_by_2045"] = float(round(sum(r["exposure"] for r in cohort)))
    return figures


LANDING = [
    "kpi_customers",
    "deposits_by_product_month",
    "loans_by_product_month",
    "fraud_cases_by_month",
    "payment_adoption_by_month",
    "interest_only_cohort",
]


def test_the_landing_figures_match(
    bank: str, duck: duckdb.DuckDBPyConnection, warehouse: tuple[WorkspaceClient, str]
) -> None:
    local_rows: dict[str, list[Row]] = {}
    remote_rows: dict[str, list[Row]] = {}
    columns: dict[str, list[str]] = {}
    for key in LANDING:
        path = query_file(key, bank)
        if not path.is_file():
            continue  # another bank's tile
        sql, params = parse(path)
        local_rows[key] = on_duckdb(duck, sql, params)
        remote_rows[key] = on_warehouse(*warehouse, bank, sql, params)
        columns[key] = [d[0] for d in duck.execute(re.sub(r":(\w+)\b", "NULL", sql)).description or []]
    local = landing_figures(local_rows, columns, bank)
    remote = landing_figures(remote_rows, columns, bank)
    print(f"\nlanding figures {bank} {AS_OF}, DuckDB:    " + ", ".join(f"{k}={v}" for k, v in local.items()))
    print(f"landing figures {bank} {AS_OF}, warehouse: " + ", ".join(f"{k}={v}" for k, v in remote.items()))
    equal, tolerated = same_row(tuple(local.values()), tuple(remote.values()))
    assert list(local) == list(remote) and equal, f"{bank}: DuckDB {local} vs warehouse {remote}"
    if tolerated:
        warnings.warn(f"landing figures on {bank}: a figure differs by one unit in the last place", stacklevel=1)
