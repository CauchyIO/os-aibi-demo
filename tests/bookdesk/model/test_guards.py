import pytest

from bookdesk.model.guards import SqlGuardError, guard_sql, invented_numbers

pytestmark = pytest.mark.unit


def test_adds_a_row_limit_to_a_plain_select() -> None:
    assert (
        guard_sql("SELECT product, COUNT(*) FROM accounts GROUP BY 1")
        == "SELECT * FROM (SELECT product, COUNT(*) FROM accounts GROUP BY 1) AS q LIMIT 200"
    )


def test_keeps_a_smaller_limit_and_strips_a_trailing_semicolon() -> None:
    assert guard_sql("select 1 limit 5;") == "select 1 limit 5"


def test_caps_a_larger_limit() -> None:
    assert guard_sql("SELECT 1 LIMIT 9999") == "SELECT 1 LIMIT 200"


def test_allows_with_and_keywords_inside_string_literals() -> None:
    guard_sql("WITH x AS (SELECT 1 AS a) SELECT * FROM x WHERE 'drop' = 'drop'")


@pytest.mark.parametrize(
    "bad",
    [
        "DELETE FROM accounts",
        "SELECT 1; DROP TABLE accounts",
        "SELECT 1 -- hi",
        "COPY accounts TO 'x.csv'",
        "SELECT * FROM accounts; SELECT 1",
        "",
    ],
)
def test_rejects_anything_that_is_not_a_single_read_only_select(bad: str) -> None:
    with pytest.raises(SqlGuardError):
        guard_sql(bad)


FACTS = (
    "Savings lost € 8.631.958 a month over nov 2025 to jan 2026, 3,91% of the book; 412 accounts moved $1,234,567 out"
)


def test_accepts_figures_that_appear_in_the_facts_in_either_locale() -> None:
    assert invented_numbers("8.631.958 left; 3,91% of the book; 412 accounts; $1,234,567", FACTS) == []


def test_accepts_years_and_small_counts() -> None:
    assert invented_numbers("Since 2024 the 3 largest movers", FACTS) == []


def test_flags_a_figure_that_is_not_in_the_facts() -> None:
    assert invented_numbers("about 9.000.000 a month and 17% of the book", FACTS) == ["9.000.000", "17"]
