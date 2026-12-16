"""
CAU-2251: the Objectives overview runs each saved query once per domain request, and the seven per-month queries
are read through their `_by_month` twins, without moving a figure or a status.

- `run_once`: within one `evaluate_domain`, a (query key, resolved parameters) pair runs once, the parameters
  compared in sorted form; mortgages as configured at c32504c (`tests/fixtures/okr_overview/cauchy-okr-c32504c.yaml`)
  runs 49 queries key result by key result and 25 through `evaluate_domain`.
- the overview, as the client asks for it (`GET /api/okr`, then `GET /api/okr/{domain}` per domain at the
  default as-of, 2026-09), sends at most 25 statements for Cauchy.
- every key result of the bank evaluates as `record_overview_baseline.py` recorded it at c32504c, at 2026-09 and
  at the baseline month 2026-06: value, series and judged months to 1e-9 relative, None for None, the same status,
  no error. These skip without `data/out/<bank>.duckdb` (`BANK_DATA_DIR`); the story's evidence run shows 0 skipped.
"""

from __future__ import annotations

import json
import math
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bookdesk.banks import okr_configs, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService, default_duckdb_paths
from bookdesk.jsonish import plain
from bookdesk.okr import evaluate_domain, evaluate_key_result, parse_okr_config, run_once
from bookdesk.routes.okr import okr_router

from .okr_builders import HAVE_DATA

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "okr_overview"
QUERIES = query_catalog()
CONFIGS = okr_configs(QUERIES)
REL = 1e-9


class Counting:
    """A `RunQuery` that counts its calls and answers no rows: what runs does not depend on the rows."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, key: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        self.calls.append((key, parameters))
        return []


def test_run_once_compares_parameters_in_sorted_form_and_remembers_a_failure() -> None:
    count = Counting()
    run = run_once(count)
    assert run("q", {"a": "1", "b": "2"}) is run("q", {"b": "2", "a": "1"})
    run("q", {"a": "1", "b": "3"})
    run("other", {"a": "1", "b": "2"})
    assert len(count.calls) == 3

    sent: list[str] = []

    def failing(key: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        sent.append(key)
        raise RuntimeError("warehouse said no")

    once = run_once(failing)
    for _ in range(2):
        with pytest.raises(RuntimeError, match="warehouse said no"):
            once("q", {})
    assert sent == ["q"]


def test_cauchy_mortgages_as_configured_at_c32504c_runs_49_queries_without_the_memory_and_25_with_it() -> None:
    text = (FIXTURES / "cauchy-okr-c32504c.yaml").read_text(encoding="utf-8")
    config = parse_okr_config(text, QUERIES.for_bank("cauchy"), "cauchy-okr-c32504c.yaml")
    mortgages = next(d for d in config.domains if d.domain == "mortgages")

    without = Counting()
    for kr in mortgages.key_results:
        evaluate_key_result(kr, "2026-09", without)
    assert len(without.calls) == 49

    with_memory = Counting()
    evaluate_domain(config, mortgages, "2026-09", with_memory)
    assert len(with_memory.calls) == 25
    assert len({(k, json.dumps(p, sort_keys=True)) for k, p in with_memory.calls}) == 25


class CountingService:
    """
    The `QueryService` the OKR route reads, counting `run_query` per bank and answering no rows. A domain's runs
    arrive from several threads at once (CAU-2253), so the count is kept under a lock.
    """

    source = "duckdb"

    def __init__(self) -> None:
        self.calls: dict[str, int] = {}
        self._lock = threading.Lock()

    def run_query(self, profile: str, query_key: str, parameters: dict[str, Any] | None = None) -> list[Any]:
        with self._lock:
            self.calls[profile] = self.calls.get(profile, 0) + 1
        return []

    def run_sql(self, profile: str, sql: str, parameters: dict[str, Any] | None = None) -> list[Any]:
        raise AssertionError("the OKR route runs saved queries only")

    def close(self) -> None:
        return None


@pytest.mark.parametrize(
    ("bank", "most", "per_domain"),
    [
        ("cauchy", 25, {"deposits": 5, "loans": 3, "primary-bank": 5, "mortgages": 3, "fraud": 3, "customers": 3}),
    ],
)
def test_the_objectives_overview_sends_at_most_25_statements_for_cauchy(
    bank: str, most: int, per_domain: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BANK_PROFILE", raising=False)
    service = CountingService()
    app = FastAPI()
    app.include_router(okr_router(CONFIGS, service), prefix="/api/okr")  # type: ignore[arg-type]
    client = TestClient(app)
    headers = {"x-bank-profile": bank}
    got: dict[str, int] = {}
    for summary in client.get("/api/okr", headers=headers).json():
        before = service.calls.get(bank, 0)
        res = client.get(f"/api/okr/{summary['domain']}", headers=headers)
        assert res.status_code == 200 and res.json()["as_of"] == "2026-09"
        got[summary["domain"]] = service.calls.get(bank, 0) - before
    assert got == per_domain
    assert sum(got.values()) <= most


BASELINE = json.loads((FIXTURES / "baseline-c32504c.json").read_text(encoding="utf-8"))
CASES = [
    (bank, as_of, domain)
    for bank, by_month in BASELINE["banks"].items()
    for as_of, domains in by_month.items()
    for domain in domains
]


def differences(a: Any, b: Any, path: str = "") -> list[str]:
    """Where two JSON values differ: numbers to `REL` relative, None only equal to None."""
    if a is None or b is None:
        return [] if a is None and b is None else [f"{path}: {a!r} != {b!r}"]
    if isinstance(a, bool) or isinstance(b, bool):
        return [] if a is b else [f"{path}: {a!r} != {b!r}"]
    if isinstance(a, int | float) and isinstance(b, int | float):
        return [] if math.isclose(a, b, rel_tol=REL, abs_tol=1e-12) else [f"{path}: {a!r} != {b!r}"]
    if isinstance(a, dict) and isinstance(b, dict):
        if a.keys() != b.keys():
            return [f"{path}: keys {sorted(set(a) ^ set(b))}"]
        return [d for k in a for d in differences(a[k], b[k], f"{path}.{k}")]
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: {len(a)} items != {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True)) for d in differences(x, y, f"{path}[{i}]")]
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


def test_the_baseline_was_recorded_at_c32504c_at_two_months() -> None:
    assert BASELINE["meta"]["commit"] == "c32504c"
    assert {b: sorted(m) for b, m in BASELINE["banks"].items()} == {
        "cauchy": ["2026-06", "2026-09"],
    }
    assert sum(d["runs"] for d in BASELINE["banks"]["cauchy"]["2026-09"].values()) == 128


@pytest.mark.skipif(not HAVE_DATA, reason="no generated data under data/out")
@pytest.mark.parametrize(("bank", "as_of", "domain"), CASES, ids=[f"{b}-{m}-{d}" for b, m, d in CASES])
def test_every_key_result_evaluates_as_it_did_at_c32504c(bank: str, as_of: str, domain: str) -> None:
    expected = BASELINE["banks"][bank][as_of][domain]["key_results"]
    config = CONFIGS[bank]
    found = next(d for d in config.domains if d.domain == domain)
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), QUERIES)
    try:
        got = plain(evaluate_domain(config, found, as_of, lambda key, p: service.run_query(bank, key, p)))
    finally:
        service.close()
    krs = got["key_results"]
    assert [k["key"] for k in krs] == [k["key"] for k in expected]
    assert [k.get("error") for k in krs] == [None] * len(krs)
    assert [k["status"] for k in krs] == [k["status"] for k in expected]
    if as_of == "2026-06":
        assert all(k["status"] == "at_baseline" for k in krs if k["baseline"]["as_of"] == "2026-06")
    found_differences: list[str] = []
    for k, want in zip(krs, expected, strict=True):
        for field in ("value", "series", "judged"):
            found_differences += differences(k[field], want[field], f"{bank}.{as_of}.{domain}.{k['key']}.{field}")
    assert found_differences == []
