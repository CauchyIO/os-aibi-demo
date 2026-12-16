"""
Every baseline recomputed from its query with its formula over the generated DuckDB files (the
"okr over the generated data" cases of tests/server/okr.test.ts at 2167673), one case per key
result: 29 Cauchy. Skipped without the data.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from bookdesk.banks import okr_configs, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService, default_duckdb_paths
from bookdesk.okr import OkrKeyResult, evaluate_key_result
from bookdesk.okr.compute import formula_columns, resolve_parameters, shift_month
from bookdesk.profiles import ProfileKey

from .okr_builders import HAVE_DATA

pytestmark = [pytest.mark.unit, pytest.mark.skipif(not HAVE_DATA, reason="no generated data under data/out")]

QUERIES = query_catalog()
CONFIGS = okr_configs(QUERIES)
CASES = [
    pytest.param(bank, k, id=f"{bank}-{d.domain}-{k.key}")
    for bank in ("cauchy",)
    for d in CONFIGS[bank].domains
    for k in d.key_results
]


@pytest.fixture(scope="module")
def service() -> Iterator[DuckDbQueryService]:
    s = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), QUERIES)
    yield s
    s.close()


def test_every_key_result_of_both_banks_is_covered() -> None:
    assert len(CASES) == 49


@pytest.mark.parametrize(("bank", "k"), CASES)
def test_recomputes_the_baseline_from_its_query_with_its_formula(
    bank: ProfileKey, k: OkrKeyResult, service: DuckDbQueryService
) -> None:
    r = evaluate_key_result(k, k.baseline.as_of, lambda key, p: service.run_query(bank, key, p))
    assert "error" not in r
    assert r["value"] is not None
    # the baseline is the value as the document states it: rounded to its unit's precision
    slack = max(abs(k.baseline.value) * 0.002, 0.00005)
    assert abs(r["value"] - k.baseline.value) <= slack, f"{r['value']} vs {k.baseline.value}"
    assert r["status"] != "unknown"
    rows = service.run_query(bank, k.formula.query, resolve_parameters(k.formula.parameters, k.baseline.as_of))
    for c in formula_columns(k.formula):
        assert c in rows[0], f"column {c}"


@pytest.mark.parametrize(("bank", "k"), [c for c in CASES if c.values[1].status_rule.kind == "glide"])  # type: ignore[union-attr]
def test_reads_at_baseline_at_the_baseline_month_and_judges_the_month_after(
    bank: ProfileKey, k: OkrKeyResult, service: DuckDbQueryService
) -> None:
    def run(key: str, p: dict[str, object]) -> list[dict[str, object]]:
        return service.run_query(bank, key, p)

    assert evaluate_key_result(k, k.baseline.as_of, run)["status"] == "at_baseline"
    assert evaluate_key_result(k, shift_month(k.baseline.as_of, 1), run)["status"] in ("on_track", "behind", "breached")
