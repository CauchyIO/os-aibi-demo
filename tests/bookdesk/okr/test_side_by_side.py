"""
CAU-2253: `evaluate_domain` sends a domain's distinct (query, parameters) pairs side by side, at most
`MAX_PARALLEL_RUNS` at a time, each in its own copy of the caller's context, then evaluates the key results from the
shared rows.

- concurrent: the deposits' five distinct runs meet at a `Barrier(5, timeout=5)`, so a run that is not concurrent breaks
  the barrier after 5 s and fails the test instead of hanging; twelve dated runs (Cauchy loans kr3 as configured at
  c32504c) meet at a cyclic `Barrier(cap)`, and the most in flight is the cap;
- the token: the caller's `user_token` is what every run sees, also on a reused pool thread, and a value a run sets
  stays in that run;
- a failure: deposits over DuckDB with `savings_flow_vs_rate_gap` raising marks only its key result unknown, sends
  it once, and leaves the others as the c32504c record has them (skips without `data/out/<bank>.duckdb`; the story's
  evidence run shows 0 skipped);
- the plan (`distinct_runs`) is exactly the distinct pairs a sequential evaluation asks for.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bookdesk.app import ForwardedIdentityMiddleware
from bookdesk.banks import okr_configs, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService, default_duckdb_paths, user_token
from bookdesk.jsonish import plain
from bookdesk.okr import (
    MAX_PARALLEL_RUNS,
    OkrDomain,
    distinct_runs,
    evaluate_domain,
    evaluate_key_result,
    parse_okr_config,
    run_once,
)
from bookdesk.routes.okr import okr_router

from .okr_builders import HAVE_DATA
from .test_overview_runs import BASELINE, differences

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "okr_overview"
QUERIES = query_catalog()
CONFIGS = okr_configs(QUERIES)
Cauchy = CONFIGS["cauchy"]
AT_C32504C = parse_okr_config(
    (FIXTURES / "cauchy-okr-c32504c.yaml").read_text(encoding="utf-8"),
    QUERIES.for_bank("cauchy"),
    "cauchy-okr-c32504c.yaml",
)


def domain_of(config: Any, name: str) -> OkrDomain:
    found: OkrDomain = next(d for d in config.domains if d.domain == name)
    return found


def twelve_dated_runs() -> OkrDomain:
    """Loans kr3 at c32504c alone: `interest_only_affordability_summary` with `as_of`, one run per series month."""
    loans = domain_of(AT_C32504C, "loans")
    kr3 = next(kr for kr in loans.key_results if kr.key == "kr3")
    domain = loans.model_copy(update={"key_results": [kr3]})
    assert len(distinct_runs(domain, "2026-09")) == 2 * MAX_PARALLEL_RUNS
    return domain


class AtTheBarrier:
    """
    A `RunQuery` that waits for the others at a barrier and records who passed and who broke it. After the barrier a
    run stays in flight for `hold` seconds, so a run started beyond the cap would be counted beside it.
    """

    def __init__(self, parties: int, hold: float = 0.0) -> None:
        self.barrier = threading.Barrier(parties, timeout=5)
        self.hold = hold
        self.lock = threading.Lock()
        self.passed: list[str] = []
        self.broken: list[str] = []
        self.in_flight = 0
        self.most_in_flight = 0

    def __call__(self, key: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        label = f"{key} {sorted(parameters.items())}"
        with self.lock:
            self.in_flight += 1
            self.most_in_flight = max(self.most_in_flight, self.in_flight)
        try:
            self.barrier.wait()
            with self.lock:
                self.passed.append(label)
            time.sleep(self.hold)
        except threading.BrokenBarrierError:
            with self.lock:
                self.broken.append(label)
            raise
        finally:
            with self.lock:
                self.in_flight -= 1
        return []


def test_a_domains_distinct_runs_are_in_flight_together() -> None:
    deposits = domain_of(Cauchy, "deposits")
    n = len(distinct_runs(deposits, "2026-09"))
    assert n == 5 and n <= MAX_PARALLEL_RUNS
    stub = AtTheBarrier(n)
    result = evaluate_domain(Cauchy, deposits, "2026-09", stub)
    assert stub.broken == []
    assert len(stub.passed) == n
    assert not any("Barrier" in str(kr.get("error", "")) for kr in result["key_results"])


def test_no_more_than_the_cap_are_in_flight() -> None:
    domain = twelve_dated_runs()
    stub = AtTheBarrier(MAX_PARALLEL_RUNS, hold=0.1)  # cyclic: two rounds of the cap
    evaluate_domain(AT_C32504C, domain, "2026-09", stub)
    assert stub.broken == []
    assert len(stub.passed) == 2 * MAX_PARALLEL_RUNS
    assert stub.most_in_flight == MAX_PARALLEL_RUNS


def test_every_run_sees_the_callers_token_and_keeps_its_own() -> None:
    domain = twelve_dated_runs()
    barrier = threading.Barrier(MAX_PARALLEL_RUNS, timeout=5)
    lock = threading.Lock()
    first: list[str | None] = []
    kept: list[tuple[str, str | None]] = []

    def run(key: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        with lock:
            first.append(user_token.get())
        mine = f"set in the run for {parameters['as_of']}"
        user_token.set(mine)
        barrier.wait()  # every run of this round has set its own value before any reads it again
        with lock:
            kept.append((mine, user_token.get()))
        return []

    token = user_token.set("the caller's token")
    try:
        evaluate_domain(AT_C32504C, domain, "2026-09", run)
        assert user_token.get() == "the caller's token"
    finally:
        user_token.reset(token)
    # the second round runs on the threads the first round used and set a value in
    assert first == ["the caller's token"] * (2 * MAX_PARALLEL_RUNS)
    assert len(kept) == 2 * MAX_PARALLEL_RUNS
    assert all(seen == mine for mine, seen in kept)
    assert user_token.get() is None


def test_the_forwarded_token_reaches_every_run_of_a_domain_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """Through the app's middleware and the route's worker thread, as on Databricks: every run sees the token."""
    monkeypatch.delenv("BANK_PROFILE", raising=False)
    lock = threading.Lock()
    seen: list[str | None] = []

    class TokenReading:
        source = "duckdb"

        def run_query(self, profile: str, query_key: str, parameters: dict[str, Any] | None = None) -> list[Any]:
            with lock:
                seen.append(user_token.get())
            return []

    app = FastAPI()
    app.add_middleware(ForwardedIdentityMiddleware)
    app.include_router(okr_router(CONFIGS, TokenReading()), prefix="/api/okr")  # type: ignore[arg-type]
    headers = {"x-bank-profile": "cauchy", "x-forwarded-email": "ana@bank.example", "x-forwarded-access-token": "tok-1"}
    res = TestClient(app).get("/api/okr/deposits", headers=headers)
    assert res.status_code == 200
    assert seen == ["tok-1"] * 5


def test_run_once_sends_a_pair_once_when_two_threads_ask_together() -> None:
    entered = threading.Event()
    release = threading.Event()
    sent: list[str] = []

    def slow(key: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        sent.append(key)
        entered.set()
        release.wait(timeout=5)
        return [{"key": key}]

    once = run_once(slow)
    got: list[Any] = []
    first = threading.Thread(target=lambda: got.append(once("q", {"a": 1})))
    first.start()
    assert entered.wait(timeout=5)
    second = threading.Thread(target=lambda: got.append(once("q", {"a": 1})))
    second.start()
    time.sleep(0.1)  # the second caller is now waiting for the first one's rows
    release.set()
    first.join(timeout=5)
    second.join(timeout=5)
    assert sent == ["q"]
    assert len(got) == 2 and got[0] is got[1]


@pytest.mark.skipif(not HAVE_DATA, reason="no generated data under data/out")
def test_a_failing_query_marks_only_its_key_results_unknown() -> None:
    failing = "savings_flow_vs_rate_gap"
    deposits = domain_of(Cauchy, "deposits")
    readers = {kr.key for kr in deposits.key_results if kr.formula.query == failing}
    assert readers == {"kr2"}
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), QUERIES)
    lock = threading.Lock()
    sent: list[str] = []

    def run(key: str, parameters: dict[str, Any]) -> list[Any]:
        if key == failing:
            with lock:
                sent.append(key)
            raise RuntimeError(f"warehouse said no to {key}")
        return service.run_query("cauchy", key, parameters)

    try:
        got = plain(evaluate_domain(Cauchy, deposits, "2026-09", run))
    finally:
        service.close()
    assert sent == [failing]
    expected = {k["key"]: k for k in BASELINE["banks"]["cauchy"]["2026-09"]["deposits"]["key_results"]}
    found_differences: list[str] = []
    for kr in got["key_results"]:
        if kr["key"] in readers:
            assert kr["status"] == "unknown"
            assert kr["error"] == f"warehouse said no to {failing}"
            assert kr["value"] is None
            continue
        want = expected[kr["key"]]
        assert "error" not in kr
        assert kr["status"] == want["status"]
        for field in ("value", "series", "judged"):
            found_differences += differences(kr[field], want[field], f"cauchy.deposits.{kr['key']}.{field}")
    assert found_differences == []
    assert {kr["key"] for kr in got["key_results"]} == set(expected)


PLANS = [
    (name, config, domain.domain, as_of)
    for name, config in (("cauchy", Cauchy), ("cauchy-c32504c", AT_C32504C))
    for domain in config.domains
    for as_of in ("2026-09", "2026-06")
]


@pytest.mark.parametrize(("name", "config", "domain", "as_of"), PLANS, ids=[f"{n}-{d}-{m}" for n, _, d, m in PLANS])
def test_the_plan_is_what_the_evaluation_asks_for(name: str, config: Any, domain: str, as_of: str) -> None:
    found = domain_of(config, domain)
    asked: list[tuple[str, dict[str, Any]]] = []

    def record(key: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        asked.append((key, parameters))
        return []

    for kr in found.key_results:
        evaluate_key_result(kr, as_of, record)
    distinct: list[tuple[str, dict[str, Any]]] = []
    for pair in asked:
        if pair not in distinct:
            distinct.append(pair)
    assert distinct_runs(found, as_of) == distinct
