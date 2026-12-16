import pytest

from bookdesk.agents.types import js_round, make_format, mean, months_before, n, sentence

pytestmark = pytest.mark.unit


def test_walks_months_backwards_and_forwards_across_year_ends() -> None:
    assert months_before("2026-01", 1) == "2025-12"
    assert months_before("2026-01", -1) == "2026-02"
    assert months_before("2026-03", 12) == "2025-03"


def test_formats_money_and_shares() -> None:
    assert make_format("USD").money(1234.5) == "$1,235"
    assert make_format("USD").pct(0.1234) == "12.3%"
    assert make_format("EUR").money(1234.5) == "€\u00a01.235"
    assert make_format("EUR").pct(0.1234) == "12,3%"
    assert sentence("scam fraud rose") == "Scam fraud rose"
    assert mean([]) == 0


def test_number_coercion_follows_javascript() -> None:
    assert n(None) == 0 and n("") == 0 and n("abc") == 0
    assert n("12") == 12 and isinstance(n("12"), int)
    assert n(2.5) == 2.5 and n(True) == 1
    assert n(float("nan")) == 0
    assert js_round(2.5) == 3 and js_round(-2.5) == -2
