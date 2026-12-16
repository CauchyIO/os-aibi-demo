"""The three example dashboards of tests/fixtures/dashboards/, for the tests that need a valid specification."""

from __future__ import annotations

from pathlib import Path

from bookdesk.dashboards.spec import DashboardSpec, parse_spec

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "dashboards"
NAMES = ["cauchy_savings_since_rate_cut.json", "cauchy_scam_cases.json", "cauchy_customer_kpis.json"]


def load_fixture(name: str) -> DashboardSpec:
    return parse_spec((FIXTURES / name).read_text(encoding="utf-8"))


def raw_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")
