"""
The page context of an Ask question (CAU-2215), with a fake model and a fake query service, no network: it reaches
both prompts and never the SQL, the SQL guard still applies, a figure the page showed is not evidence for the number
guard, a context over its caps is refused with 400, a request without one is today's, and with the comparison on both
sides get it (ours in the prompts, Genie One's as one line before the question) while the parent span records it.
"""

from __future__ import annotations

from typing import Any

import mlflow
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from bookdesk.api_types import PAGE_PANELS_MAX, PageContext, PagePanel
from bookdesk.banks import banks
from bookdesk.genie import CuratedGenie, ModelGenie
from bookdesk.genie.compare import AskComparison
from bookdesk.genie.context import context_line, context_text
from bookdesk.genie.genie_one import GenieOneClient
from bookdesk.genie.settings import GenieOneSettings
from bookdesk.model import ModelRequest, ModelResponse, StructuredResponse
from bookdesk.model.model_service import T
from bookdesk.routes.genie import genie_router

from .fake_mcp import FakeGenieOne
from .test_compare import OURS, PREAMBLE, FakeAsk, as_user, settle, traces  # noqa: F401  # fixtures
from .test_model_genie import FakeService

pytestmark = pytest.mark.unit

# the Cauchy deposits page as the panel sends it: the net-flow chart's headline carries € 10,3 mln., not in the rows
OUTFLOW = "Largest monthly outflow: € 10,3 mln. from savings in Nov 2025"
CONTEXT = PageContext(
    path="/deposits",
    title="Deposits and margin",
    question="Did the savings rate cut earn its margin, or did it cost the relationships?",
    as_of="2026-09",
    panels=[
        PagePanel(
            message=OUTFLOW,
            subject="Net flow per month by product, EUR, interest excluded",
            source="deposit_net_flow_by_product_month",
        )
    ],
)
QUESTION = "Why did savings drop in November 2025?"
SQL = "SELECT product, COUNT(*) AS accounts FROM accounts GROUP BY 1"
FALLBACK = "1 row; the figures are in the table below."


class PromptModel:
    """Answers with the given SQL and summary, and keeps every request it was sent."""

    provider = "anthropic"
    model = "fake-model"

    def __init__(self, summary: str, sql: str = SQL) -> None:
        self.summary = summary
        self.sql = sql
        self.requests: list[ModelRequest] = []

    def complete(self, req: ModelRequest) -> ModelResponse:
        self.requests.append(req)
        return ModelResponse(text=self.summary, input_tokens=1, output_tokens=1)

    def complete_json(self, req: ModelRequest, schema: type[T]) -> StructuredResponse[T]:
        self.requests.append(req)
        value: BaseModel = schema.model_validate({"sql": self.sql, "note": "by product"})
        return StructuredResponse(value=value, input_tokens=1, output_tokens=1)  # type: ignore[arg-type]


def ask_genie(model: PromptModel) -> tuple[ModelGenie, FakeService]:
    service = FakeService()
    questions = {key: b.questions for key, b in banks().items()}
    return ModelGenie(service, model, CuratedGenie(service, questions)), service  # type: ignore[arg-type]


def test_the_context_reaches_both_prompts_and_never_the_sql() -> None:
    model = PromptModel("1234 savings accounts.")
    g, service = ask_genie(model)
    answer = g.ask("cauchy", QUESTION, CONTEXT)
    sql_request, summary_request = model.requests
    for req in (sql_request, summary_request):
        assert req.user.startswith(context_text(CONTEXT))
        assert OUTFLOW in req.user and "deposit_net_flow_by_product_month" in req.user
    assert sql_request.user.endswith(f"Question: {QUESTION}")
    assert "not tables" in sql_request.user and "not data" in sql_request.user
    # only the model's SQL ran, guarded; nothing of the page reached a statement
    ran = " ".join(service.sql)
    assert "Largest monthly outflow" not in ran and "deposit_net_flow_by_product_month" not in ran and "10,3" not in ran
    assert service.sql[-1] == answer.sql == f"SELECT * FROM ({SQL}) AS q LIMIT 200"


def test_a_question_with_context_still_passes_the_sql_guard() -> None:
    g, service = ask_genie(PromptModel("x", sql="DELETE FROM accounts"))
    answer = g.ask("cauchy", QUESTION, CONTEXT)
    assert "DELETE" not in " ".join(service.sql) and answer.rows == []
    g, _ = ask_genie(PromptModel("1234 savings accounts."))
    answer = g.ask("cauchy", QUESTION, CONTEXT)
    assert answer.sql.endswith("AS q LIMIT 200") and answer.rows == [{"product": "savings", "accounts": 1234}]
    assert answer.summary == "1234 savings accounts."


def test_a_summary_repeating_a_figure_of_the_page_but_not_of_the_rows_falls_back() -> None:
    g, _ = ask_genie(PromptModel("Savings lost € 10,3 mln. in Nov 2025, as the page shows."))
    assert g.ask("cauchy", QUESTION, CONTEXT).summary == FALLBACK


def test_without_a_context_the_prompts_are_todays() -> None:
    model = PromptModel("1234 savings accounts.")
    g, _ = ask_genie(model)
    g.ask("cauchy", QUESTION)
    with_page = PromptModel("1234 savings accounts.")
    g2, _ = ask_genie(with_page)
    g2.ask("cauchy", QUESTION, CONTEXT)
    sql_request, summary_request = model.requests
    assert sql_request.user == f"Question: {QUESTION}"
    assert summary_request.user.startswith(f"Question: {QUESTION}\nSQL: ")
    # the system prompts are the same with and without the page: the context is in the user message only
    assert [r.system for r in model.requests] == [r.system for r in with_page.requests]


def test_the_curated_list_accepts_the_context_and_ignores_it() -> None:
    service = FakeService()
    curated = CuratedGenie(service, {key: b.questions for key, b in banks().items()})  # type: ignore[arg-type]
    assert curated.ask("cauchy", "what is the weather", CONTEXT) == curated.ask("cauchy", "what is the weather")


def router_client(ask: FakeAsk) -> TestClient:
    app = FastAPI()
    app.include_router(genie_router(ask), prefix="/api/genie")
    return TestClient(app)


def wire(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = CONTEXT.model_dump(by_alias=True, exclude_none=True)
    body.update(overrides)
    return body


@pytest.mark.parametrize(
    "context",
    [
        wire(title="T" * 81),
        wire(question="Q" * 301),
        wire(path="/" + "p" * 120),
        wire(panels=[{"message": "M" * 301, "source": "interest_rates"}]),
        wire(panels=[{"message": "m", "subject": "S" * 401, "source": "interest_rates"}]),
        wire(panels=[{"message": "m", "source": "s" * 65}]),
        wire(panels=[{"message": "m", "source": "interest_rates"}] * (PAGE_PANELS_MAX + 1)),
        wire(panels=[{"message": "m", "source": "DROP TABLE x"}]),
        wire(asOf="Nov 2025"),
        wire(sql="SELECT 1"),
        "the deposits page",
    ],
    ids=[
        "title",
        "question",
        "path",
        "message",
        "subject",
        "source",
        "panels",
        "source-shape",
        "as-of",
        "extra",
        "text",
    ],
)
def test_a_context_over_its_caps_or_out_of_shape_gets_400(context: Any) -> None:
    ask = FakeAsk()
    res = router_client(ask).post(
        "/api/genie/ask", headers={"x-bank-profile": "cauchy"}, json={"question": QUESTION, "context": context}
    )
    assert res.status_code == 400 and res.json()["error"].startswith("The page context is too long or not in its shape")
    assert ask.contexts == []  # nothing was asked


def test_a_context_at_its_caps_is_taken_and_reaches_the_ask() -> None:
    ask = FakeAsk()
    full = wire(
        title="T" * 80,
        question="Q" * 300,
        path="/" + "p" * 119,
        panels=[{"message": "M" * 300, "subject": "S" * 400, "source": "s" * 64}] * PAGE_PANELS_MAX,
    )
    res = router_client(ask).post(
        "/api/genie/ask", headers={"x-bank-profile": "cauchy"}, json={"question": QUESTION, "context": full}
    )
    assert res.status_code == 200
    (sent,) = ask.contexts
    assert sent is not None and sent.title == "T" * 80 and len(sent.panels) == PAGE_PANELS_MAX


def test_a_request_without_context_is_unchanged() -> None:
    ask = FakeAsk()
    res = router_client(ask).post("/api/genie/ask", headers={"x-bank-profile": "cauchy"}, json={"question": QUESTION})
    assert res.status_code == 200 and res.json() == OURS.model_dump(by_alias=True)
    assert ask.contexts == [None]


def comparison_with(model: PromptModel, fake: FakeGenieOne) -> tuple[AskComparison, FakeService]:
    g, service = ask_genie(model)
    client = GenieOneClient(
        "https://h/m", poll_intervals=(0.01,), deadline_s=5.0, cancel_s=0.1, http_client=fake.http_client
    )
    settings = {"cauchy": GenieOneSettings(compare=True, preamble=PREAMBLE)}
    return AskComparison(g, client, settings, {"cauchy": "book_desk_cauchy"}), service


def test_with_the_comparison_on_both_sides_get_the_context(as_user: None, traces: None) -> None:  # noqa: F811
    fake = FakeGenieOne()
    model = PromptModel("Savings lost € 10,3 mln. in Nov 2025, as the page shows.")
    compared, _ = comparison_with(model, fake)
    answer = compared.ask("cauchy", QUESTION, CONTEXT)
    settle(compared, answer)
    # ours: the page in both prompts; its figure is not evidence, so the summary falls back and the guard passes it
    assert all(r.user.startswith(context_text(CONTEXT)) for r in model.requests)
    assert answer.summary == FALLBACK
    assert answer.comparison.book_desk.number_guard is not None and answer.comparison.book_desk.number_guard.passed
    # Genie One's: the preamble, then the page as one line right before the question
    line = context_line(CONTEXT)
    assert "\n" not in line and line.startswith('Context: the user is looking at the page "Deposits and margin"')
    assert OUTFLOW in line
    assert fake.calls[0] == ("genie_ask", {"question": f"{PREAMBLE}\n\n{line}\n{QUESTION}"})
    # the comparison records the context on its parent span
    mlflow.flush_trace_async_logging()
    assert answer.comparison.trace_id
    trace = mlflow.get_trace(answer.comparison.trace_id)
    assert trace is not None
    (root,) = [s for s in trace.data.spans if s.parent_id is None]
    assert root.inputs["context"]["path"] == "/deposits" and root.inputs["context"]["panels"][0]["message"] == OUTFLOW


def test_with_the_comparison_on_and_no_context_genie_one_gets_the_question_as_before(as_user: None) -> None:  # noqa: F811
    fake = FakeGenieOne()
    compared, _ = comparison_with(PromptModel("1234 savings accounts."), fake)
    settle(compared, compared.ask("cauchy", QUESTION))
    assert fake.calls[0] == ("genie_ask", {"question": f"{PREAMBLE}\n\n{QUESTION}"})


def test_plain_mode_puts_the_context_line_before_the_question_alone() -> None:
    plain = GenieOneSettings(compare=True, preamble=PREAMBLE, use_preamble=False)
    assert plain.question_for_genie(QUESTION, "Context: x.") == f"Context: x.\n{QUESTION}"
    assert plain.question_for_genie(QUESTION) == QUESTION
