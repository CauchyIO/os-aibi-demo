"""
Applies every key result's formula to its query as of a month. The only I/O is the `run` function
handed in, so the same code evaluates over DuckDB in dev, over the SQL warehouse on Databricks, and
in a test over hand-made rows. The result is the wire shape of `src/ui/types/okr-types.ts`
(`OkrKeyResultResult`, `OkrDomainResult`): the configuration as written, optional fields absent
when the file leaves them out, then the computed fields.
"""

from __future__ import annotations

import contextvars
import json
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from bookdesk.okr.compute import (
    MonthValue,
    Row,
    describe_formula,
    expected_on_glide,
    formula_value,
    progress_of,
    resolve_parameters,
    shift_month,
    status_of,
)
from bookdesk.okr.schema import OkrConfig, OkrDomain, OkrKeyResult

RunQuery = Callable[[str, dict[str, Any]], Sequence[Row]]

# How many months of history the series carries for the sparkline when the query gives them cheaply.
SERIES_MONTHS = 12

# How many of one domain's distinct statements are in flight at once (CAU-2253): enough for the widest
# domain (five), few enough that one overview cannot flood the warehouse.
MAX_PARALLEL_RUNS = 6


def _canonical(key: str, parameters: dict[str, Any]) -> tuple[str, str]:
    return key, json.dumps(parameters, sort_keys=True, default=str)


def run_once(run: RunQuery) -> RunQuery:
    """
    `run` with a memory for one evaluation: the same saved query with the same resolved parameters,
    compared in canonical form (sorted keys), runs once and every later call gets the same rows. A
    failure is remembered too, so a failing query is not sent again within the evaluation (CAU-2251).
    Safe across threads: a pair being sent holds its own lock, so a second caller waits for its rows
    instead of sending it again (CAU-2253).
    """
    seen: dict[tuple[str, str], Sequence[Row] | Exception] = {}
    pending: dict[tuple[str, str], threading.Lock] = {}
    guard = threading.Lock()

    def once(key: str, parameters: dict[str, Any]) -> Sequence[Row]:
        k = _canonical(key, parameters)
        with guard:
            lock = pending.setdefault(k, threading.Lock())
        with lock:
            if k not in seen:
                try:
                    seen[k] = run(key, parameters)
                except Exception as err:  # remembered and raised again below, for every key result that asks
                    seen[k] = err
            hit = seen[k]
        if isinstance(hit, Exception):
            raise hit
        return hit

    return once


def _wire(model: Any) -> dict[str, Any]:
    dumped: dict[str, Any] = model.model_dump(by_alias=True, exclude_unset=True)
    return dumped


def _series_months(as_of: str) -> list[str]:
    return [shift_month(as_of, i - (SERIES_MONTHS - 1)) for i in range(SERIES_MONTHS)]


def _judged_months(kr: OkrKeyResult, as_of: str) -> list[str]:
    months = kr.status_rule.months
    return [shift_month(as_of, i - (months - 1)) for i in range(months)]


def _asked_months(kr: OkrKeyResult, as_of: str) -> list[str] | None:
    """
    The months whose parameters a key result sends its query with, or None when one run answers every
    month (the formula names a `month_column`): one run per month of the series when a parameter
    carries the month, otherwise the query is a snapshot and only the judged months are asked.
    """
    if kr.formula.month_column:
        return None
    dated = any(isinstance(v, str) and "{as_of" in v for v in (kr.formula.parameters or {}).values())
    return _series_months(as_of) if dated else _judged_months(kr, as_of)


def planned_runs(kr: OkrKeyResult, as_of: str) -> list[tuple[str, dict[str, Any]]]:
    """The (query, resolved parameters) pairs `evaluate_key_result` sends, in its order."""
    months = _asked_months(kr, as_of)
    return [
        (kr.formula.query, resolve_parameters(kr.formula.parameters, month))
        for month in ([as_of] if months is None else months)
    ]


def distinct_runs(domain: OkrDomain, as_of: str) -> list[tuple[str, dict[str, Any]]]:
    """
    Every pair the domain's key results send, each once, in first-asked order. A key result whose
    plan cannot be made is left out; its own evaluation meets the same error.
    """
    pairs: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
    for kr in domain.key_results:
        try:
            planned = planned_runs(kr, as_of)
        except Exception:  # evaluate_key_result resolves the same parameters and meets it, as before
            continue
        for key, parameters in planned:
            pairs.setdefault(_canonical(key, parameters), (key, parameters))
    return list(pairs.values())


def run_side_by_side(run: RunQuery, pairs: Sequence[tuple[str, dict[str, Any]]]) -> None:
    """
    Sends `pairs` through `run`, at most `MAX_PARALLEL_RUNS` at a time, and returns when all are done.
    `run` is the evaluation's `run_once`, so the rows and the failures stay in its memory for the key
    results to read. A pool thread does not carry the caller's context variables, among them the
    on-behalf-of `user_token`, so each run gets its own copy of the caller's context, made here in the
    calling thread: the warehouse sees the user's token in every run, and a value a run sets stays in
    its copy (CAU-2253).
    """
    if len(pairs) < 2:
        return  # nothing to overlap: the evaluation sends it in the caller's own context
    runs = [(contextvars.copy_context(), key, parameters) for key, parameters in pairs]
    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_RUNS, len(runs)), thread_name_prefix="okr-run") as pool:
        # leaving the block waits for every run; a failure stays in its future and in the memory, and the
        # key results that read it report it when they are evaluated
        for context, key, parameters in runs:
            pool.submit(context.run, run, key, parameters)


def evaluate_key_result(kr: OkrKeyResult, as_of: str, run: RunQuery) -> dict[str, Any]:
    rule = kr.status_rule
    judged_months = _judged_months(kr, as_of)
    base: dict[str, Any] = {
        **_wire(kr),
        "as_of": as_of,
        "how_measured": describe_formula(kr),
        "resolved_parameters": resolve_parameters(kr.formula.parameters, as_of),
    }

    def with_expected(month: str, value: float | None) -> MonthValue:
        # the line to the targets exists from the baseline month on; before it there was nothing to follow
        if rule.kind == "glide" and month >= kr.baseline.as_of:
            return {"month": month, "value": value, "expected": expected_on_glide(kr, month)}
        return {"month": month, "value": value}

    try:
        series: list[MonthValue] = []
        asked = _asked_months(kr, as_of)
        if asked is None:
            # one query answers every month
            rows = run(kr.formula.query, resolve_parameters(kr.formula.parameters, as_of))
            series = [with_expected(m, formula_value(kr.formula, rows, m)) for m in _series_months(as_of)]
        else:
            # the parameters pick the month (`_asked_months`)
            for month in asked:
                rows = run(kr.formula.query, resolve_parameters(kr.formula.parameters, month))
                series.append(with_expected(month, formula_value(kr.formula, rows, month)))
        judged = [s for s in series if s["month"] in judged_months]
        value = next((s["value"] for s in series if s["month"] == as_of), None)
        status = "at_baseline" if as_of <= kr.baseline.as_of and value is not None else status_of(kr, rule, judged)
        return {
            **base,
            "value": value,
            "series": series,
            "judged": judged,
            "status": status,
            "progress": progress_of(kr, value),
        }
    except Exception as err:  # a failing query or a missing column: the key result reads "not measured"
        return {
            **base,
            "value": None,
            "series": [],
            "judged": [],
            "status": "unknown",
            "progress": None,
            "error": str(err),
        }


def evaluate_domain(config: OkrConfig, domain: OkrDomain, as_of: str, run: RunQuery) -> dict[str, Any]:
    """
    One domain as of a month (`OkrDomainResult`); key results that read the same rows share one run.
    The domain's distinct runs are sent side by side first (`run_side_by_side`), then each key result
    is evaluated in the caller's thread from the rows they left in the memory (CAU-2253).
    """
    run = run_once(run)
    run_side_by_side(run, distinct_runs(domain, as_of))
    return {
        "bank": config.bank,
        "domain": domain.domain,
        "title": domain.title,
        "page": domain.page,
        "objective": domain.objective,
        "impediments": list(domain.impediments),
        "as_of": as_of,
        "key_results": [evaluate_key_result(kr, as_of, run) for kr in domain.key_results],
    }


def domain_summaries(config: OkrConfig | None) -> list[dict[str, Any]]:
    """`OkrDomainSummary[]`: what GET /api/okr lists."""
    return [
        {
            "domain": d.domain,
            "title": d.title,
            "page": d.page,
            "objective": d.objective,
            "key_results": len(d.key_results),
        }
        for d in (config.domains if config else [])
    ]
