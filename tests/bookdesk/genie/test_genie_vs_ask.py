"""
The offline comparison script (scripts/genie_vs_ask.py, CAU-2218): its twelve questions, each expected figure
from a saved query over DuckDB, the figure search in an answer, and the Markdown it writes, over the fake Ask and
the fake Genie One server. The run on acc is the session's.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from bookdesk.banks import query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService, default_duckdb_paths, user_token

from .fake_mcp import FakeGenieOne
from .test_compare import comparison

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "genie_vs_ask.py"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("genie_vs_ask", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["genie_vs_ask"] = module
    spec.loader.exec_module(module)
    return module


gva = _script()


def test_the_five_recorded_questions_each_have_an_expected_figure() -> None:
    questions = gva.load_questions()
    assert len(questions) == 5 and {q.bank for q in questions} == {"cauchy"}
    figures = gva.load_figures()
    assert sorted(figures) == sorted(q.name for q in questions)
    catalog = query_catalog()
    for q in questions:
        assert catalog.get(q.bank, figures[q.name]["query"]) is not None, q.name  # a saved query, never SQL


def test_reduce_filters_then_sums_ratios_and_picks_the_largest_group() -> None:
    rows = [
        {"month": "2026-09", "origin": "acquired:A", "d": 5, "b": 100},
        {"month": "2026-09", "origin": "acquired:B", "d": 0, "b": 50},
        {"month": "2026-09", "origin": "legacy", "d": 50, "b": 100},
        {"month": "2026-08", "origin": "acquired:A", "d": 99, "b": 100},
    ]
    spec = {
        "where": {"month": "2026-09", "origin": {"prefix": "acquired:"}},
        "ratio": ["d", "b"],
        "group_by": "origin",
    }
    assert gva.reduce_rows(rows, spec) == (0.05, "acquired:A")
    assert gva.reduce_rows(rows, {"where": {"origin": ["legacy", "acquired:B"]}, "sum": "b"}) == (150.0, None)
    with pytest.raises(ValueError, match="no row is left"):
        gva.reduce_rows(rows, {"where": {"month": "2030-01"}, "sum": "b"})


@pytest.mark.parametrize(
    ("expected", "rows", "summary", "found"),
    [
        (9157.0, [{"active": 9157}], "", True),
        (9157.0, [], "We have 9.157 active customers.", True),
        (8087805.0, [], "€ 8,1 mln. moved out in January.", True),
        (134429353.0, [], "CD balances were $134.4 million.", True),
        (0.413, [], "Noninterest-bearing deposits are 41.3% of the book.", True),
        (0.0119, [{"share": "0.0119"}], "", True),
        (9157.0, [{"active": 9300}], "about 9,300", False),
    ],
)
def test_the_expected_figure_is_found_in_the_rows_or_the_summary(
    expected: float, rows: list[dict[str, object]], summary: str, found: bool
) -> None:
    assert gva.figure_found(expected, rows, summary) is found


def test_the_expected_figures_over_duckdb(have_data: bool) -> None:
    if not have_data:
        pytest.skip("no generated data under data/out")
    duckdb = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), query_catalog())
    figures = gva.load_figures()
    got = {
        q.name: gva.reduce_rows(
            duckdb.run_query(q.bank, figures[q.name]["query"], figures[q.name].get("parameters") or {}), figures[q.name]
        )
        for q in gva.load_questions()
    }
    # the figures CAU-2210's recorded answers quote, where they quote one
    assert got["cauchy_customers"] == (9157.0, None)
    assert got["cauchy_fraud_cost_september"] == (8975.0, None)
    assert got["cauchy_savings_outflow_january"] == (8087805.0, None)


def test_a_run_renders_one_row_per_question_with_both_sides(tmp_path: Path) -> None:
    question = gva.Question("cauchy_customers", "cauchy", "How many customers do we have?")
    expected = gva.Expected(9157.0, None, "customers on the book")
    reset = user_token.set("user-token-forwarded-by-the-platform")
    try:
        quick = comparison(FakeGenieOne())
        answered = gva.settled(quick, quick.ask("cauchy", question.question), 10)
        slow = comparison(FakeGenieOne(never_finishes=True), deadline_s=0.3, cancel_s=0.1)
        timed_out = gva.settled(slow, slow.ask("cauchy", question.question), 10)
    finally:
        user_token.reset(reset)
    text = gva.render(
        [(question, expected, answered), (question, expected, timed_out)],
        {"date": "2026-10-20 21:00 UTC", "mode": "preamble", "workspace": "fake"},
    )
    assert "## Run of 2026-10-20 21:00 UTC (preamble)" in text
    assert "| 1 | cauchy | How many customers do we have? | 9,157 | answered | yes |" in text
    assert "| timeout | no |" in text and "Reason: Genie One gave no answer within 0.3 s" in text
    assert "Expected figure found: Book Desk 2 of 2, Genie One 1 of 2." in text
    out = tmp_path / "genie-vs-ask.md"
    gva.write(out, text)
    gva.write(out, text)
    written = out.read_text(encoding="utf-8")
    assert written.startswith("# Genie One beside the Book Desk's Ask") and written.count("## Run of") == 2
