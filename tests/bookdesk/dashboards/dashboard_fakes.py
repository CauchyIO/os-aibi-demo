"""Fakes the dashboard job's tests share (CAU-2164): a model that answers with a recorded reply, a query service
that answers a fixed run, and the two recorded replies of tests/fixtures/dashboards/replies/."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import BaseModel

from bookdesk.model import ModelRequest, ModelResponse, StructuredResponse
from bookdesk.model.model_service import Provider

T = TypeVar("T", bound=BaseModel)

REPLIES = Path(__file__).resolve().parents[2] / "fixtures" / "dashboards" / "replies"

# The fixed run of cauchy_savings_since_rate_cut.json: what each of its tiles' queries answers.
FIXED_ROWS: dict[str, list[dict[str, Any]]] = {
    "deposits_by_product_month": [
        {"month": "2026-08", "product": "savings", "balance": 1250000000},
        {"month": "2026-08", "product": "current", "balance": 800000000},
        {"month": "2026-09", "product": "savings", "balance": 1240000000},
        {"month": "2026-09", "product": "current", "balance": 810000000},
    ],
    "sql": [
        {"month": "2026-07", "net_flow": -450000},
        {"month": "2026-08", "net_flow": -520000},
        {"month": "2026-09", "net_flow": -610000},
    ],
}


def reply(name: str) -> str:
    return (REPLIES / f"{name}.json").read_text(encoding="utf-8")


class RecordedModel:
    """The model seam answering every structured request with one recorded reply."""

    provider: Provider = "anthropic"
    model = "claude-sonnet-5-5"

    def __init__(self, text: str) -> None:
        self.text = text
        self.requests: list[ModelRequest] = []

    def complete(self, req: ModelRequest) -> ModelResponse:
        self.requests.append(req)
        return ModelResponse(self.text, 1200, 180)

    def complete_json(self, req: ModelRequest, schema: type[T]) -> StructuredResponse[T]:
        self.requests.append(req)
        return StructuredResponse(schema.model_validate_json(self.text), 1200, 180)


class FixedService:
    """The QueryService seam over the fixed run; `fail` names a query key (or `sql`) that raises."""

    source: Literal["duckdb"] = "duckdb"

    def __init__(self, fail: str | None = None) -> None:
        self.fail = fail
        self.calls: list[str] = []

    def run_query(self, profile: str, query_key: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self.calls.append(query_key)
        if query_key == self.fail:
            raise TimeoutError("the warehouse did not answer")
        return [dict(r) for r in FIXED_ROWS.get(query_key, [])]

    def run_sql(self, profile: str, sql: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self.calls.append("sql")
        if self.fail == "sql":
            raise TimeoutError("the warehouse did not answer")
        return [dict(r) for r in FIXED_ROWS["sql"]]

    def close(self) -> None:
        pass
