"""Builders for the OKR tests: a key result in the shape the TypeScript tests used, and the data check."""

from __future__ import annotations

from typing import Any

from bookdesk.config import DATA_OUT_DIR
from bookdesk.okr import OkrKeyResult
from bookdesk.okr.schema import OkrFormula

HAVE_DATA = (DATA_OUT_DIR / "cauchy.duckdb").is_file()

FLOWS: list[dict[str, Any]] = [
    {"month": "2026-07", "product": "savings", "net_flow": -816573, "end_balance": 100},
    {"month": "2026-08", "product": "savings", "net_flow": -593251, "end_balance": 100},
    {"month": "2026-09", "product": "savings", "net_flow": -595347, "end_balance": 100},
    {"month": "2026-09", "product": "payment", "net_flow": 1_000_000, "end_balance": 100},
]


def kr_dict(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "key": "kr1",
        "title": "Savings net flow",
        "unit": "money",
        "direction": "higher",
        "baseline": {"value": -557117, "as_of": "2026-06"},
        "targets": [{"horizon": "2026-12", "value": -300000}, {"horizon": "2027-12", "value": 0}],
        "status_rule": {
            "kind": "threshold",
            "months": 1,
            "judge": "each",
            "on_track_at": -300000,
            "breached_at": -900000,
        },
        "formula": {
            "kind": "measure",
            "query": "deposit_net_flow_by_product_month",
            "month_column": "month",
            "filters": [{"column": "product", "equals": "savings"}],
            "measure": {"column": "net_flow", "aggregate": "mean"},
            "window": {"kind": "last_months", "months": 3},
        },
        "caveats": ["one"],
        "how_to_read": "read it",
    }
    base.update(over)
    return base


def kr(**over: Any) -> OkrKeyResult:
    return OkrKeyResult.model_validate(kr_dict(**over))


def formula(**over: Any) -> OkrFormula:
    """The default formula with keys replaced; a key given as None is left out (month_column keeps its null)."""
    merged = {**kr_dict()["formula"], **over}
    return OkrFormula.model_validate({k: v for k, v in merged.items() if v is not None or k == "month_column"})
