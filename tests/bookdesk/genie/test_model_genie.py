"""The model-backed Ask with a fake model and a fake query service: the SQL guard, the retry, the summary guard and
the summary's one retry (CAU-2226)."""

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import mlflow
import pytest
from pydantic import BaseModel

from bookdesk.api_types import PageContext, PagePanel, Row
from bookdesk.banks import banks
from bookdesk.data import QueryError
from bookdesk.genie import CuratedGenie, ModelGenie
from bookdesk.model import ModelError, ModelRequest, ModelResponse, StructuredResponse
from bookdesk.model.model_service import T
from bookdesk.profiles import ProfileKey

pytestmark = pytest.mark.unit


class FakeService:
    source = "duckdb"

    def __init__(self) -> None:
        self.sql: list[str] = []

    def run_query(self, profile: ProfileKey, query_key: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        return []

    def run_sql(self, profile: ProfileKey, sql: str, parameters: dict[str, Any] | None = None) -> list[Row]:
        self.sql.append(sql)
        if "information_schema" in sql:
            return [
                {
                    "table_name": "accounts",
                    "column_name": "account_id",
                    "data_type": "VARCHAR",
                    "table_comment": "One row per deposit account.",
                    "column_comment": "Account id; the key.",
                },
                {
                    "table_name": "accounts",
                    "column_name": "product",
                    "data_type": "VARCHAR",
                    "table_comment": "One row per deposit account.",
                    "column_comment": "Deposit product.",
                },
            ]
        if "DISTINCT" in sql:
            return [{"v": "savings"}]
        if "MIN(month)" in sql:
            return [{"f": "2024-10", "t": "2026-09"}]
        if "broken" in sql:
            raise QueryError("DuckDB: no such column")
        return [{"product": "savings", "accounts": 1234}]

    def close(self) -> None:
        pass


class FakeModel:
    """SQL replies in order; a summary for every summary call, or several in turn (the last repeats). Keeps the
    summary requests."""

    provider = "anthropic"
    model = "fake-model"

    def __init__(self, sql_replies: list[dict[str, Any]], summary: str | list[str]) -> None:
        self.sql_replies = list(sql_replies)
        self.summaries = [summary] if isinstance(summary, str) else list(summary)
        self.requests: list[ModelRequest] = []

    def complete(self, req: ModelRequest) -> ModelResponse:
        self.requests.append(req)
        text = self.summaries.pop(0) if len(self.summaries) > 1 else self.summaries[0]
        return ModelResponse(text=text, input_tokens=1, output_tokens=1)

    def complete_json(self, req: ModelRequest, schema: type[T]) -> StructuredResponse[T]:
        if not self.sql_replies:
            raise ModelError("no reply left")
        value: BaseModel = schema.model_validate(self.sql_replies.pop(0))
        return StructuredResponse(value=value, input_tokens=1, output_tokens=1)  # type: ignore[arg-type]


def genie(model: FakeModel) -> tuple[ModelGenie, FakeService]:
    service = FakeService()
    questions = {key: b.questions for key, b in banks().items()}
    return ModelGenie(service, model, CuratedGenie(service, questions)), service  # type: ignore[arg-type]


def test_guards_the_sql_adds_the_limit_and_keeps_an_honest_summary() -> None:
    g, service = genie(
        FakeModel(
            [{"sql": "SELECT product, COUNT(*) AS accounts FROM accounts GROUP BY 1", "note": "by product"}],
            "1234 savings accounts.",
        )
    )
    answer = g.ask("cauchy", "How many accounts per product?")
    assert answer.provider == "model" and answer.model == "fake-model" and answer.note == "by product"
    assert answer.sql.endswith("AS q LIMIT 200") and service.sql[-1] == answer.sql
    assert answer.rows == [{"product": "savings", "accounts": 1234}]
    assert answer.summary == "1234 savings accounts."


def test_rejects_a_summary_that_invents_a_number() -> None:
    g, _ = genie(
        FakeModel([{"sql": "SELECT product, COUNT(*) AS accounts FROM accounts GROUP BY 1"}], "About 9999 accounts.")
    )
    assert g.ask("cauchy", "How many?").summary == "1 row; the figures are in the table below."


def test_gives_the_summary_room_to_think_and_keeps_the_rows_decimals() -> None:
    # claude-sonnet-5-5 thinks before it writes: at 200 tokens the summary came back empty (CAU-2244)
    budgets: list[int] = []
    systems: list[str] = []

    class Recording(FakeModel):
        def complete(self, req: ModelRequest) -> ModelResponse:
            budgets.append(req.max_tokens)
            systems.append(req.system)
            return super().complete(req)

    sql = "SELECT product, COUNT(*) AS accounts FROM accounts GROUP BY 1"
    g, _ = genie(Recording([{"sql": sql}], "1234 accounts."))
    assert g.ask("cauchy", "How many accounts per product?").summary == "1234 accounts."
    assert budgets and min(budgets) >= 1000
    # "0,20" for the rows' 0.2 was refused by the number guard; the model keeps the rows' decimals instead
    assert "no trailing zero" in systems[0]


def test_refuses_writes_and_retries_once_with_the_error() -> None:
    g, service = genie(FakeModel([{"sql": "DELETE FROM accounts"}, {"sql": "SELECT 1 AS broken"}], "x"))
    answer = g.ask("cauchy", "Delete everything")
    assert answer.summary.startswith("The query failed: DuckDB: no such column")
    assert "DELETE" not in " ".join(service.sql)


def test_says_so_when_the_question_cannot_be_answered() -> None:
    g, _ = genie(FakeModel([{"sql": None, "note": "The desk holds no weather."}], "x"))
    answer = g.ask("cauchy", "What is the weather?")
    assert answer.rows == [] and answer.summary == "The desk holds no weather."


def test_says_plainly_when_the_model_reply_cannot_be_read() -> None:
    # a reply cut mid-JSON (seen on acc at 1,200 tokens) is a plain message, never a validation dump
    g, service = genie(FakeModel([], "x"))
    answer = g.ask("cauchy", "Which savings customers moved money out, and what do they still hold?")
    assert answer.rows == [] and answer.sql == ""
    assert not any("LIMIT 200" in q for q in service.sql)  # no answer query ran, only the schema reads
    assert answer.summary == "The model's answer could not be read. Ask again, or ask it in smaller steps."


def test_gives_the_sql_reply_room_for_a_long_query() -> None:
    from bookdesk.genie.model_genie import SQL_REPLY_TOKENS

    assert SQL_REPLY_TOKENS >= 4000


# ---- the summary's one retry (CAU-2226) ------------------------------------------------------------------------

COUNT_SQL = "SELECT product, COUNT(*) AS accounts FROM accounts GROUP BY 1"
INVENTED = "About 9999 accounts."  # 9999 is in no row
CLEAN = "1234 savings accounts."
FALLBACK = "1 row; the figures are in the table below."
MODULE_LOG = "bookdesk.genie.model_genie"


def summary_logs(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == MODULE_LOG and r.levelno == logging.INFO]


def test_an_invented_figure_then_a_clean_summary_returns_the_clean_one_after_one_retry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeModel([{"sql": COUNT_SQL}], [INVENTED, CLEAN])
    g, _ = genie(model)
    with caplog.at_level(logging.INFO, logger=MODULE_LOG):
        answer = g.ask("cauchy", "How many accounts per product?")
    assert answer.summary == CLEAN
    assert len(model.requests) == 2  # the summary and its one retry
    (record,) = summary_logs(caplog)
    message = record.getMessage()
    assert "cauchy" in message and "9999" in message  # the bank and the refused figure
    assert "1234" not in message and "savings" not in message  # never the rows


def test_two_invented_summaries_return_the_fallback(caplog: pytest.LogCaptureFixture) -> None:
    model = FakeModel([{"sql": COUNT_SQL}], [INVENTED, "Roughly 8888 accounts."])
    g, _ = genie(model)
    with caplog.at_level(logging.INFO, logger=MODULE_LOG):
        assert g.ask("cauchy", "How many?").summary == FALLBACK
    assert len(model.requests) == 2  # never a third
    first, second = summary_logs(caplog)
    assert "9999" in first.getMessage() and "8888" in second.getMessage()


def test_a_clean_first_summary_makes_no_retry(caplog: pytest.LogCaptureFixture) -> None:
    model = FakeModel([{"sql": COUNT_SQL}], [CLEAN, INVENTED])
    g, _ = genie(model)
    with caplog.at_level(logging.INFO, logger=MODULE_LOG):
        assert g.ask("cauchy", "How many?").summary == CLEAN
    assert len(model.requests) == 1 and summary_logs(caplog) == []


def test_the_retry_prompt_names_the_rejected_figures_and_the_rule() -> None:
    model = FakeModel([{"sql": COUNT_SQL}], ["About 9999 accounts, 4321 more than last month.", CLEAN])
    g, _ = genie(model)
    g.ask("cauchy", "How many?")
    first, retry = model.requests
    assert retry.system == first.system  # the same summariser
    assert retry.user.startswith(first.user)  # the same question, SQL and rows
    added = retry.user[len(first.user) :]
    assert "9999" in added and "4321" in added  # each refused figure, by name
    assert "Use only figures that appear in the rows or the row count" in added
    assert "without a number" in added
    assert "1234" not in added  # a figure the rows hold is not named as refused


def test_the_retry_keeps_the_page_context_out_of_the_guards_facts() -> None:
    # the second summary takes a figure only the page showed: refused, as on the first try (CAU-2215)
    context = PageContext(path="/deposits", title="Deposits", panels=[PagePanel(message="4858 accounts", source="q")])
    model = FakeModel([{"sql": COUNT_SQL}], [INVENTED, "4858 accounts, as the page shows."])
    g, _ = genie(model)
    assert g.ask("cauchy", "How many?", context).summary == FALLBACK
    assert all("Deposits" in r.user for r in model.requests)  # the page went with both requests


class FailingRetry(FakeModel):
    def complete(self, req: ModelRequest) -> ModelResponse:
        if self.requests:
            raise ModelError("the model went away")
        return super().complete(req)


def test_a_model_error_on_the_retry_gives_the_fallback_and_says_why(caplog: pytest.LogCaptureFixture) -> None:
    g, _ = genie(FailingRetry([{"sql": COUNT_SQL}], INVENTED))
    with caplog.at_level(logging.INFO, logger=MODULE_LOG):
        assert g.ask("cauchy", "How many?").summary == FALLBACK
    warning = [r.getMessage() for r in caplog.records if r.name == MODULE_LOG and r.levelno == logging.WARNING]
    assert warning == ["Ask: the summary for cauchy could not be written: ModelError"]


@pytest.fixture
def traces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Tracing on, into a file store under tmp_path; off again afterwards (tests/conftest.py keeps it off)."""
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    previous = mlflow.get_tracking_uri()
    mlflow.set_tracking_uri((tmp_path / "mlruns").as_uri())
    mlflow.set_experiment("verify-ask-summary-retry")
    mlflow.tracing.enable()
    try:
        yield
    finally:
        mlflow.tracing.disable()
        mlflow.set_tracking_uri(previous)


def ask_span_attributes(model: FakeModel) -> dict[str, Any]:
    g, _ = genie(model)
    g.ask("cauchy", "How many?")
    mlflow.flush_trace_async_logging()
    trace_id = mlflow.get_last_active_trace_id()
    assert trace_id
    trace = mlflow.get_trace(trace_id)
    assert trace is not None
    (span,) = [s for s in trace.data.spans if s.name == "ask"]
    return dict(span.attributes)


def test_the_trace_records_the_retry_and_the_rejected_figures(traces: None) -> None:
    clean = ask_span_attributes(FakeModel([{"sql": COUNT_SQL}], CLEAN))
    assert clean["summary_retry"] is False and "summary_rejected_figures" not in clean
    retried = ask_span_attributes(FakeModel([{"sql": COUNT_SQL}], [INVENTED, CLEAN]))
    assert retried["summary_retry"] is True and retried["summary_rejected_figures"] == ["9999"]
    assert "summary_retry_rejected_figures" not in retried
    refused = ask_span_attributes(FakeModel([{"sql": COUNT_SQL}], [INVENTED, "Roughly 8888 accounts."]))
    assert refused["summary_retry_rejected_figures"] == ["8888"]
    ours = [{k: v for k, v in a.items() if k.startswith("summary_")} for a in (clean, retried, refused)]
    assert "1234" not in json.dumps(ours)  # never the rows (the span's own outputs hold the answer, as before)
