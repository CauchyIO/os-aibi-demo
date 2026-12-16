"""
The 6 curated Ask questions against the local book (CAU-2221): each summary's figures equal those an
independent query recomputes, formatted by `bookdesk.fmt` in the bank's locale; every number in a summary is
one of them (or a year or threshold the question names); a list cut by a LIMIT says "the top N of M"; the
filters follow the question's words (live loans for "hold" and "mature", current clients, the 2032 window).
Skips without `data/out/<bank>.duckdb` (`BANK_DATA_DIR`); the story's evidence run shows 0 skipped.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from typing import Any

import duckdb
import pytest

from bookdesk.banks import bank, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data.duckdb_query_service import DuckDbQueryService, default_duckdb_paths
from bookdesk.fmt import format_decimal, format_money, format_month, format_percent, locale_for
from bookdesk.genie import CuratedGenie

pytestmark = pytest.mark.unit

NOT_LIVE = "('paid_off', 'charged_off')"  # written the other way round from the app's LIVE list on purpose
NUMBER = re.compile(r"\d(?:[\d.,]*\d)?")


class Expect:
    """The figures one question must state, formatted as `bookdesk.fmt` writes them for the bank."""

    def __init__(self, key: str) -> None:
        self.currency = bank(key).profile.currency
        self.locale = locale_for(self.currency)
        self.figures: list[str] = []
        self.constants: list[str] = []  # years and thresholds the question itself names

    def count(self, v: float) -> Expect:
        self.figures.append(format_decimal(v, self.locale, 0, 0))
        return self

    def money(self, v: float) -> Expect:
        self.figures.append(format_money(v, self.currency))
        return self

    def pct(self, share: float, digits: int = 1) -> Expect:
        self.figures.append(format_percent(share, self.locale, digits))
        return self

    def num(self, v: float, digits: int) -> Expect:
        self.figures.append(format_decimal(v, self.locale, digits, digits))
        return self

    def month(self, m: str) -> Expect:
        self.figures.append(format_month(m))
        return self

    def top(self, limit: int, total: float) -> Expect:
        self.figures.append(
            f"the top {format_decimal(limit, self.locale, 0, 0)} of {format_decimal(total, self.locale, 0, 0)}"
        )
        return self

    def const(self, *text: str) -> Expect:
        self.constants.extend(text)
        return self


def one(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[Any, ...]:
    row = con.execute(sql).fetchone()
    assert row is not None
    return tuple(row)


# --------------------------------------------------------------------------------------------- Cauchy


def cauchy_movers(con: duckdb.DuckDBPyConnection) -> Expect:
    cut = one(con, "SELECT month_from FROM story_events WHERE event_id = 'CB-E2'")[0]
    customers, total, top = one(
        con,
        f"""WITH holders AS (SELECT DISTINCT customer_id FROM loans
                             WHERE product = 'mortgage' AND status_at_window_end NOT IN {NOT_LIVE}),
             moved AS (SELECT t.customer_id, -SUM(t.amount) AS amount FROM transactions t
                       JOIN customers c USING (customer_id) JOIN holders USING (customer_id)
                       WHERE t.category = 'outflow_to_competitor' AND t.month >= '{cut}' AND c.segment = 'affluent'
                       GROUP BY 1)
            SELECT COUNT(*), SUM(amount), MAX(amount) FROM moved""",
    )
    assert customers == 187  # the issue's count
    return Expect("cauchy").count(customers).money(total).money(round(top)).top(20, customers).const("November 2025")


def cauchy_adoption(con: duckdb.DuckDBPyConnection) -> Expect:
    customers, first, last = one(
        con,
        "SELECT COUNT(DISTINCT customer_id), strftime(MIN(opened_date), '%Y-%m'), strftime(MAX(opened_date), '%Y-%m') "
        "FROM accounts WHERE product = 'payment'",
    )
    return Expect("cauchy").count(customers).month(first).month(last)


def cauchy_interest_only(con: duckdb.DuckDBPyConnection) -> Expect:
    loans, amount, paid_off = one(
        con,
        f"""SELECT COUNT(*) FILTER (WHERE l.status_at_window_end NOT IN {NOT_LIVE}),
                   SUM(l.original_amount) FILTER (WHERE l.status_at_window_end NOT IN {NOT_LIVE}),
                   COUNT(*) FILTER (WHERE l.status_at_window_end = 'paid_off')
            FROM loans l JOIN customers c USING (customer_id)
            WHERE l.product = 'mortgage' AND l.is_interest_only AND c.age >= 55 AND year(l.maturity_date) <= 2032""",
    )
    assert paid_off == 45 and loans == 143  # 190 loans in the window, 45 paid off and 2 charged off left out
    return Expect("cauchy").count(loans).money(amount).top(50, loans).const("55", "2032")


def cauchy_energy(con: duckdb.DuckDBPyConnection) -> Expect:
    month, loans, outstanding, book, with_headroom, headroom = one(
        con,
        f"""WITH live AS (
              SELECT l.energy_label IN ('D', 'E', 'F', 'G') AS d_to_g, b.month, b.outstanding_balance AS bal,
                     0.8 * l.current_property_value - b.outstanding_balance AS room
              FROM loans l JOIN loan_balances_monthly b USING (loan_id)
              WHERE l.product = 'mortgage' AND l.status_at_window_end NOT IN {NOT_LIVE}
                AND b.month = (SELECT MAX(month) FROM loan_balances_monthly))
            SELECT MAX(month), COUNT(*) FILTER (WHERE d_to_g), SUM(bal) FILTER (WHERE d_to_g), SUM(bal),
                   COUNT(*) FILTER (WHERE d_to_g AND room >= 20000), SUM(greatest(room, 0)) FILTER (WHERE d_to_g)
            FROM live""",
    )
    e = Expect("cauchy").count(loans).money(outstanding).month(month).pct(outstanding / book).money(book)
    return e.count(with_headroom).money(headroom).const(format_money(20000, "EUR"), "80%")


def cauchy_fraud(con: duckdb.DuckDBPyConnection) -> Expect:
    total, on_payment, first, last = one(
        con,
        """SELECT SUM(f.loss_amount), SUM(f.loss_amount) FILTER (WHERE a.product = 'payment'),
                  MIN(f.month), MAX(f.month)
           FROM fraud_cases f JOIN accounts a USING (account_id)""",
    )
    month, loss, cases, pay_cases = one(
        con,
        """SELECT f.month, SUM(f.loss_amount), COUNT(*), COUNT(*) FILTER (WHERE a.product = 'payment')
           FROM fraud_cases f JOIN accounts a USING (account_id) GROUP BY 1 ORDER BY 2 DESC LIMIT 1""",
    )
    e = Expect("cauchy").money(total).money(on_payment).month(first).month(last)
    return e.month(month).money(round(loss)).count(cases).count(pay_cases)


def cauchy_candidates(con: duckdb.DuckDBPyConnection) -> Expect:
    customers = one(
        con,
        f"""WITH held AS (
              SELECT customer_id, product FROM accounts WHERE closed_date IS NULL
              UNION SELECT customer_id, product FROM loans WHERE status_at_window_end NOT IN {NOT_LIVE}
              UNION SELECT customer_id, product FROM insurance_policies WHERE end_date IS NULL)
            SELECT COUNT(*) FROM customers c
            WHERE c.churned_date IS NULL
              AND (SELECT COUNT(DISTINCT product) FROM held h WHERE h.customer_id = c.customer_id) >= 3
              AND c.customer_id NOT IN (SELECT customer_id FROM held WHERE product = 'payment')""",
    )[0]
    return Expect("cauchy").count(customers).top(50, customers)


CASES: dict[str, tuple[str, str, Callable[[duckdb.DuckDBPyConnection], Expect]]] = {
    "cauchy-movers": ("cauchy", "Which affluent customers moved savings out", cauchy_movers),
    "cauchy-adoption": ("cauchy", "How many customers opened a payment account", cauchy_adoption),
    "cauchy-interest-only": ("cauchy", "Which interest-only mortgage borrowers", cauchy_interest_only),
    "cauchy-energy": ("cauchy", "How much of the mortgage book has energy label", cauchy_energy),
    "cauchy-fraud": ("cauchy", "What did fraud cost per month", cauchy_fraud),
    "cauchy-candidates": ("cauchy", "Which customers hold three or more products", cauchy_candidates),
}


@pytest.fixture(scope="module")
def genie() -> CuratedGenie:
    if not all((DATA_OUT_DIR / f"{key}.duckdb").is_file() for key in ("cauchy",)):
        pytest.skip(f"no local books in {DATA_OUT_DIR}")
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), query_catalog())
    return CuratedGenie(service, {key: bank(key).questions for key in ("cauchy",)})


def test_the_cases_cover_every_curated_question() -> None:
    for key in ("cauchy",):
        prefixes = [p for k, p, _ in CASES.values() if k == key]
        questions = [q.question for q in bank(key).questions]
        assert len(questions) == 6
        assert sorted(next(p for p in prefixes if q.startswith(p)) for q in questions) == sorted(prefixes)


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_summary_states_the_recomputed_figures_in_the_banks_locale(case: str, genie: CuratedGenie) -> None:
    key, prefix, expect = CASES[case]
    entry = next(q for q in bank(key).questions if q.question.startswith(prefix))
    answer = genie.ask(key, entry.question)
    assert answer.matched_question == entry.question and answer.rows
    with duckdb.connect(str(DATA_OUT_DIR / f"{key}.duckdb"), read_only=True) as con:
        expected = expect(con)
    summary = answer.summary
    for figure in expected.figures:
        assert figure in summary, f"{case}: {figure!r} not in {summary!r}"
    allowed = {t for text in (*expected.figures, *expected.constants) for t in NUMBER.findall(text)}
    for token in NUMBER.findall(summary):
        assert token in allowed, f"{case}: {token!r} in {summary!r} is no recomputed figure"
    limit = re.search(r"\bLIMIT\s+(\d+)\s*$", entry.sql)
    if limit:
        assert re.search(rf"the top {limit.group(1)} of [\d.,]+", summary), f"{case}: a LIMIT list says the top N of M"


def test_the_filters_follow_the_questions_words() -> None:
    cauchy = {q.question: q for q in bank("cauchy").questions}
    io = next(q for t, q in cauchy.items() if t.startswith("Which interest-only"))
    assert "by the end of 2032" in io.question and "DATE '2032-12-31'" in io.sql
    for q in (io, next(q for t, q in cauchy.items() if "still hold a mortgage" in t)):
        assert "status_at_window_end IN ('current', 'delinquent')" in q.sql, q.question


def test_no_summary_reads_the_row_count() -> None:
    for key in ("cauchy",):
        for q in bank(key).questions:
            assert "len(rows)" not in inspect.getsource(q.summarise), q.question
