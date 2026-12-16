"""The catalog check and the number guard each compared answer carries (CAU-2218)."""

from __future__ import annotations

import pytest

from bookdesk.api_types import Row
from bookdesk.genie.checks import catalog_check, guard_text, number_guard, table_references

pytestmark = pytest.mark.unit

BANK = "book_desk_cauchy"


def test_tables_after_from_join_and_a_comma_list_but_not_ctes_subqueries_or_functions() -> None:
    sql = """WITH movers AS (SELECT account_id FROM `book_desk_cauchy`.cauchy.transactions t WHERE t.amount < 0)
    SELECT m.account_id, EXTRACT(MONTH FROM b.month_date) AS m
    FROM movers m, book_desk_cauchy.cauchy.regions r
    JOIN book_desk_cauchy.cauchy.accounts AS a ON a.account_id = m.account_id
    LEFT JOIN (SELECT * FROM other_cat.s.t) x ON TRUE
    WHERE a.product = 'from samples.x.y' AND EXISTS (SELECT 1 FROM read_files('/Volumes/v'))"""
    assert table_references(sql) == [
        ["book_desk_cauchy", "cauchy", "transactions"],
        ["book_desk_cauchy", "cauchy", "regions"],
        ["book_desk_cauchy", "cauchy", "accounts"],
        ["other_cat", "s", "t"],
    ]


def test_genie_sql_inside_the_bank_catalog_passes() -> None:
    check = catalog_check(["SELECT COUNT(*) FROM book_desk_cauchy.cauchy.customers"], BANK)
    assert (check.status, check.catalogs, check.outside, check.unresolved) == ("inside", [BANK], [], [])


def test_sql_that_reads_another_catalog_is_marked_outside() -> None:
    check = catalog_check(
        [
            "SELECT * FROM book_desk_cauchy.cauchy.loans l JOIN samples.nyctaxi.trips t ON TRUE",
            "SELECT 1 FROM BOOK_DESK_OTHER.other.loans",
        ],
        BANK,
    )
    assert check.status == "outside" and check.outside == ["samples", "book_desk_other"]
    assert check.model_dump(by_alias=True)["bankCatalog"] == BANK


def test_an_unqualified_table_is_unknown_without_a_default_and_inside_with_the_banks() -> None:
    genie = catalog_check(["SELECT * FROM customers"], BANK)
    assert (genie.status, genie.unresolved) == ("unknown", ["customers"])
    ours = catalog_check(["SELECT * FROM customers"], BANK, default_catalog=BANK)
    assert ours.status == "inside"
    assert catalog_check([], BANK).status == "unknown"  # no SQL: nothing to tell


def test_the_number_guard_reads_the_summary_against_the_rows() -> None:
    rows = [{"active": 9157, "churned": 843}]
    assert number_guard("There are **9,157** active customers.", [rows]).passed
    invented = number_guard("There are 9,157 active customers, up 4.2% on 8,788.", [rows])
    assert not invented.passed and invented.invented == ["4.2", "8,788"]
    # a figure from an earlier query of the same answer counts too
    assert number_guard("8,788 then 9,157", [[{"n": 8788}], rows]).passed


def test_a_link_back_into_the_workspace_is_not_a_figure() -> None:
    summary = "**9,157** customers. [Explore in Databricks](https://adb-1234567890123456.7.azuredatabricks.net/x?o=1234567890123456)"
    assert "1234567890123456" not in guard_text(summary)
    assert number_guard(summary, [[{"active": 9157}]]).passed


def test_a_table_in_the_summary_is_rows_not_prose_and_each_invented_figure_is_named_once() -> None:
    summary = "About € 9,9 mln. moved, € 9,9 mln. in all.\n\n| total |\n| --- |\n| 8087805.0 |\n"
    guard = number_guard(summary, [[{"total": 8087805.0}]])
    assert guard.invented == ["9,9"]  # the table's cell is not a figure the summary invents; 9,9 once


@pytest.mark.parametrize(
    ("summary", "rows"),
    [
        ("About € 8,1 mln. moved.", [{"moved": 8087805.34}]),  # Dutch, in millions
        ("41.3% paid no interest: $674.8M of $1.63B.", [{"share": 0.413044, "nib": 674812455.0, "all": 1.6337e9}]),
        ("41% paid no interest.", [{"share": 0.41304391}]),
        ("€ 8.087.805 in 401 transfers.", [{"moved": 8087805.0, "n": 401}]),
        ("The share is 41.3% of deposits.", [{"share_pct": 41.304}]),  # a row already in percent (round 2)
        ("Deposits were $674.8M.", [{"amt_m": 674.81}]),  # a row already in millions
    ],
)
def test_a_figure_written_as_a_rounding_of_a_row_in_its_unit_is_in_the_rows(summary: str, rows: list[Row]) -> None:
    # both sides are judged alike: a rounding at the written precision, after % and mln./M/B (CAU-2219)
    guard = number_guard(summary, [rows])
    assert guard.passed and guard.invented == [] and guard.from_page == []


def test_a_rounding_is_not_a_looser_match_and_a_page_figure_is_named_apart() -> None:
    rows = [{"moved": 8087805.34}]
    assert number_guard("About € 8,2 mln. moved.", [rows]).invented == ["8,2"]  # 8,09 does not round to 8,2
    assert number_guard("About 42% paid no interest.", [[{"share": 0.41304391}]]).invented == ["42"]
    page = 'Context: the page "Deposits and margin" shows: Largest monthly outflow: € 10,3 mln. in Nov 2025.'
    guard = number_guard("€ 8,1 mln. moved, below the page's € 10,3 mln.", [rows], page)
    assert guard.passed and guard.invented == [] and guard.from_page == ["10,3"]
    # a figure whose digits sit inside a longer figure of the page is not from the page (round 2)
    assert number_guard("777 moved.", [rows], "Context: 17775 accounts.").invented == ["777"]
