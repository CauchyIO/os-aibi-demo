"""
The bank's saved query `interest_only_at_risk` over the local Cauchy book (CAU-2222): only live interest-only loans (the
paid-off and charged-off ones left out, as CAU-2221's curated answer counts them), and a `loans` column that counts
them all before the limit cuts the list. Skips without `data/out/cauchy.duckdb` (`BANK_DATA_DIR`); the story's evidence
run shows 0 skipped.
"""

from __future__ import annotations

import duckdb
import pytest

from bookdesk.banks import query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data.duckdb_query_service import DuckDbQueryService, default_duckdb_paths

pytestmark = pytest.mark.unit

BOOK = DATA_OUT_DIR / "cauchy.duckdb"
LIVE = ("current", "delinquent")


@pytest.fixture(scope="module")
def rows() -> list[dict[str, object]]:
    if not BOOK.is_file():
        pytest.skip(f"no local Cauchy book at {BOOK}")
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), query_catalog())
    try:
        return [dict(r) for r in service.run_query("cauchy", "interest_only_at_risk")]  # the file's default limit
    finally:
        service.close()


def statuses(loan_ids: list[object]) -> dict[str, str]:
    with duckdb.connect(str(BOOK), read_only=True) as con:
        found = con.execute(
            "SELECT loan_id, status_at_window_end FROM loans WHERE list_contains($ids, loan_id)", {"ids": loan_ids}
        ).fetchall()
    return {str(loan_id): str(status) for loan_id, status in found}


def test_the_query_lists_only_live_loans(rows: list[dict[str, object]]) -> None:
    found = statuses([r["loan_id"] for r in rows])
    assert len(found) == len(rows) == 100  # the file's `-- @param limit INT = 100`
    assert set(found.values()) <= set(LIVE), sorted(set(found.values()))


def test_the_total_column_counts_the_143_live_loans_before_the_limit(rows: list[dict[str, object]]) -> None:
    assert {r["loans"] for r in rows} == {143}  # of 190 in the window: 45 paid off and 2 charged off left out


def test_the_total_is_the_count_of_every_live_loan_in_the_window() -> None:
    if not BOOK.is_file():
        pytest.skip(f"no local Cauchy book at {BOOK}")
    with duckdb.connect(str(BOOK), read_only=True) as con:
        by_status = dict(
            con.execute(
                """SELECT l.status_at_window_end, COUNT(*) FROM loans l JOIN customers c USING (customer_id)
                   WHERE l.product = 'mortgage' AND l.is_interest_only AND c.age >= 55
                     AND l.maturity_date <= DATE '2032-12-31' GROUP BY 1"""
            ).fetchall()
        )
    assert sum(n for s, n in by_status.items() if s in LIVE) == 143
    assert by_status.get("paid_off") == 45 and by_status.get("charged_off") == 2
