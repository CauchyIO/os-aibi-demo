"""
CAU-2197: every figure a story event states is the book's. Each claim of the event texts (`story_events`, written in
`src/bankgen/profiles/<bank>.py`) is recomputed from the generated book and looked for in the text, in the bank's
digits, so a regeneration that moves a figure fails here rather than on the Overview page. The end-to-end tests
skip when the DuckDB files are absent.
"""

from __future__ import annotations

import re
from typing import Any

import duckdb
import pytest

from bookdesk.banks import query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService
from bookdesk.fmt import format_decimal

pytestmark = pytest.mark.unit

LOCALE = {"cauchy": "nl-NL"}


@pytest.fixture
def con(request: pytest.FixtureRequest, have_data: bool) -> Any:
    if not have_data:
        pytest.skip("no generated data under data/out")
    c = duckdb.connect(str(DATA_OUT_DIR / f"{request.param}.duckdb"), read_only=True)
    yield c
    c.close()


def text(con: duckdb.DuckDBPyConnection, event_id: str) -> str:
    row = con.execute("SELECT description FROM story_events WHERE event_id = ?", [event_id]).fetchone()
    assert row, f"{event_id} is in the book"
    return str(row[0])


def query(bank: str, key: str) -> list[dict[str, Any]]:
    """The saved query as the app runs it, on the bank's generated book."""
    book = DATA_OUT_DIR / f"{bank}.duckdb"
    svc = DuckDbQueryService(lambda _profile: book, {key: query_catalog().for_bank(bank)[key]})
    try:
        return svc.run_query(bank, key, {})
    finally:
        svc.close()


def num(bank: str, value: float, digits: int) -> str:
    return format_decimal(value, LOCALE[bank], digits, digits)


def rate(con: duckdb.DuckDBPyConnection, key: str, month: str) -> float:
    row = con.execute("SELECT rate_pct FROM interest_rates WHERE rate_key = ? AND month = ?", [key, month]).fetchone()
    assert row
    return float(row[0])


@pytest.mark.parametrize("con", ["cauchy"], indirect=True)
def test_cauchy_e1_adopters_hold_fewer_other_products_and_churn_less(con: duckdb.DuckDBPyConnection) -> None:
    rows = {r["cohort"]: r for r in query("cauchy", "adoption_vs_products")}
    adopters, others = rows["payment account"], rows["no payment account"]
    assert adopters["avg_other_products"] < others["avg_other_products"]
    assert adopters["churn_share"] < 0.7 * others["churn_share"]
    t = text(con, "CB-E1")
    assert "fewer other products" in t and "churn about half as often" in t
    for figure in (
        f"{num('cauchy', adopters['avg_other_products'], 2)} against {num('cauchy', others['avg_other_products'], 2)}",
        f"{num('cauchy', adopters['churn_share'] * 100, 1)}% against {num('cauchy', others['churn_share'] * 100, 1)}%",
    ):
        assert figure in t


@pytest.mark.parametrize("con", ["cauchy"], indirect=True)
def test_cauchy_e2_quotes_the_cut_and_the_competitor_in_cauchy_digits(con: duckdb.DuckDBPyConnection) -> None:
    t = text(con, "CB-E2")
    assert f"to {num('cauchy', rate(con, 'savings', '2025-11'), 2)}% in November 2025" in t
    assert f"competitors are at {num('cauchy', rate(con, 'market_savings', '2025-11'), 2)}%" in t


@pytest.mark.parametrize("con", ["cauchy"], indirect=True)
def test_cauchy_e3_the_pension_age_cohort_matures_by_2040(con: duckdb.DuckDBPyConnection) -> None:
    row = con.execute(
        "SELECT AVG(is_interest_only::INT), COUNT(*) FILTER (WHERE is_interest_only AND age_at_maturity >= 67), "
        "MAX(maturity_date) FILTER (WHERE is_interest_only AND age_at_maturity >= 67) "
        "FROM loans WHERE product = 'mortgage'"
    ).fetchone()
    live = con.execute(
        "SELECT COUNT(*) FROM loans l JOIN loan_balances_monthly m ON m.loan_id = l.loan_id AND m.month = '2026-09' "
        "WHERE l.product = 'mortgage' AND l.is_interest_only AND l.age_at_maturity >= 67 AND m.outstanding_balance > 0"
    ).fetchone()
    assert row and live
    share, cohort, last = row
    t = text(con, "CB-E3")
    assert round(share * 10) * 10 == 30 and "Roughly 30% of mortgages are interest-only" in t
    assert (
        str(last) <= "2040-12-31"
        and f"the {cohort} that mature after the borrower's pension age all mature by 2040" in t
    )
    assert f"the {live[0]} of them still live in September 2026" in t


@pytest.mark.parametrize("con", ["cauchy"], indirect=True)
def test_cauchy_e4_the_wave_hit_older_payment_accounts(con: duckdb.DuckDBPyConnection) -> None:
    rows = [
        r
        for r in query("cauchy", "fraud_rate_by_cohort")
        if r["family"] == "scam" and r["month"] in ("2026-05", "2026-06") and str(r["cohort"]).startswith("payment")
    ]
    total = sum(r["cases"] for r in rows)
    older = sum(r["cases"] for r in rows if r["cohort"] == "payment account 6 months or older")
    by_month = dict(con.execute("SELECT month, COUNT(*) FROM fraud_cases GROUP BY 1").fetchall())
    wave = (by_month["2026-05"] + by_month["2026-06"]) / 2
    base = sum(v for m, v in by_month.items() if m not in ("2026-05", "2026-06")) / (len(by_month) - 2)
    t = text(con, "CB-E4")
    assert older > total / 2
    assert f"{older} of the {total} scam cases hit accounts open six months or more" in t
    assert round(wave / base) == 6 and "six times the usual month" in t


@pytest.mark.parametrize("con", ["cauchy"], indirect=True)
def test_cauchy_e6_the_ecb_rises_while_the_savings_rate_holds(con: duckdb.DuckDBPyConnection) -> None:
    jun, sep = rate(con, "ecb_dfr", "2026-06"), rate(con, "ecb_dfr", "2026-09")
    savings = rate(con, "savings", "2026-09")
    t = text(con, "CB-E6")
    assert f"{num('cauchy', jun, 2)}% in June 2026 and {num('cauchy', sep, 2)}% in September" in t
    assert savings == rate(con, "savings", "2026-05")
    assert f"holds at {num('cauchy', savings, 2)}%, {num('cauchy', sep - savings, 2)} points below" in t


@pytest.mark.parametrize("con", ["cauchy"], indirect=True)
def test_every_text_writes_decimals_in_the_banks_digits(
    con: duckdb.DuckDBPyConnection, request: pytest.FixtureRequest
) -> None:
    bank = request.node.callspec.params["con"]
    wrong = re.compile(r"\d\.\d" if bank == "cauchy" else r"\d,\d")
    texts = [str(r[0]) for r in con.execute("SELECT description FROM story_events").fetchall()]
    assert texts and not [x for x in texts if wrong.search(x)]
