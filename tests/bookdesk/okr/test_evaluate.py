"""The evaluator over a hand-made `run`: the evaluate cases of tests/server/okr.test.ts at 2167673."""

from __future__ import annotations

from typing import Any

import pytest

from bookdesk.okr import evaluate_key_result

from .okr_builders import FLOWS, kr

pytestmark = pytest.mark.unit


def flows(_key: str, _parameters: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = FLOWS
    return rows


def test_reads_at_baseline_at_the_baseline_month_never_on_track() -> None:
    r = evaluate_key_result(kr(baseline={"value": -668390, "as_of": "2026-09"}), "2026-09", flows)
    assert r["status"] == "at_baseline"
    g = evaluate_key_result(
        kr(
            baseline={"value": -668390, "as_of": "2026-09"},
            status_rule={"kind": "glide", "months": 1, "judge": "each", "tolerance": 1},
        ),
        "2026-09",
        flows,
    )
    assert g["status"] == "at_baseline"
    by_month = {s["month"]: s for s in g["series"]}
    assert "expected" not in by_month["2026-08"]
    assert by_month["2026-09"]["expected"] == -668390


def test_runs_a_month_column_query_once_and_a_parameterised_query_per_series_month() -> None:
    calls: list[dict[str, Any]] = []

    def run(_key: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        calls.append(parameters)
        return flows(_key, parameters)

    once = evaluate_key_result(kr(), "2026-09", run)
    assert len(calls) == 1
    assert once["value"] == pytest.approx(-668390.33, abs=0.05)
    assert once["status"] == "behind"
    assert len(once["series"]) == 12
    assert [j["month"] for j in once["judged"]] == ["2026-09"]
    calls.clear()
    per_month = kr(
        status_rule={"kind": "threshold", "months": 3, "judge": "each", "on_track_at": 1, "breached_at": 0},
        formula={
            "kind": "measure",
            "query": "q",
            "parameters": {"as_of": "{as_of}"},
            "month_column": None,
            "measure": {"column": "net_flow"},
            "window": {"kind": "point"},
        },
    )
    r = evaluate_key_result(per_month, "2026-09", run)
    assert len(calls) == 12
    assert [c["as_of"] for c in calls][-3:] == ["2026-07", "2026-08", "2026-09"]
    assert len(r["judged"]) == 3
    assert r["resolved_parameters"] == {"as_of": "2026-09"}


def test_reports_a_failing_query_as_unknown_with_the_error() -> None:
    def boom(_key: str, _parameters: dict[str, Any]) -> list[dict[str, Any]]:
        raise RuntimeError("boom")

    r = evaluate_key_result(kr(), "2026-09", boom)
    assert r["status"] == "unknown"
    assert r["value"] is None
    assert r["error"] == "boom"


def test_keeps_the_configuration_as_written_absent_fields_absent() -> None:
    r = evaluate_key_result(kr(), "2026-09", flows)
    assert "digits" not in r and "agent" not in r and "stale_inputs" not in r and "error" not in r
    assert r["formula"]["month_column"] == "month" and "parameters" not in r["formula"]
    assert list(r)[-5:] == ["value", "series", "judged", "status", "progress"]
