import json
from pathlib import Path

import pytest

from bookdesk.fmt import format_decimal, format_money, format_month, format_percent, to_fixed

pytestmark = pytest.mark.unit


def test_matches_node_intl_output(fixtures_dir: Path) -> None:
    cases = json.loads((fixtures_dir / "intl-format.json").read_text())
    assert len(cases) > 40
    for c in cases:
        v = c["value"]
        assert format_money(v, "EUR") == c["money_eur"], v
        assert format_money(v, "USD") == c["money_usd"], v
        assert format_decimal(v, "nl-NL", 0, 0) == c["int_nl"], v
        assert format_decimal(v, "en-US", 0, 0) == c["int_us"], v
        assert format_decimal(v, "nl-NL") == c["loc_nl"], v
        assert format_decimal(v, "en-US") == c["loc_us"], v
        assert format_decimal(v, "nl-NL", 0, 2) == c["loc2_nl"], v
        assert format_decimal(v, "en-US", 0, 2) == c["loc2_us"], v
        for d in range(4):
            assert format_percent(v, "nl-NL", d) == c[f"pct{d}_nl"], (v, d)
            assert format_percent(v, "en-US", d) == c[f"pct{d}_us"], (v, d)
            assert format_decimal(v, "nl-NL", d, d) == c[f"num{d}_nl"], (v, d)
            assert format_decimal(v, "en-US", d, d) == c[f"num{d}_us"], (v, d)
            assert to_fixed(v, d) == c[f"fixed{d}"], (v, d)


def test_month_names_are_english() -> None:
    assert format_month("2026-09") == "Sep 2026"
    assert format_month("2026-01-15") == "Jan 2026"
    assert format_month("latest") == "latest"
