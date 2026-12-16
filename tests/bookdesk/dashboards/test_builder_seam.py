"""The builder seam, extended backward-compatibly by CAU-2184: old builders and old results keep working."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import pytest

from bookdesk.dashboards.builder import (
    Answer,
    BuildCost,
    BuildEvent,
    BuildResult,
    Clarification,
    ClarifyingQuestion,
    Progress,
    call_build,
)
from bookdesk.dashboards.fixture_builder import FixtureDashboardBuilder
from bookdesk.dashboards.spec import DashboardSpec

from ..state.state_dbs import load_fixture

pytestmark = pytest.mark.unit

COST = BuildCost(tool_calls=0, input_tokens=0, output_tokens=0, seconds=0.0)


def test_a_result_of_the_first_version_still_validates_and_reads_as_unreviewed() -> None:
    result = BuildResult(spec=load_fixture("cauchy_customer_kpis.json"), note="n", cost=COST)
    assert (result.review, result.rounds, result.agents) == (None, 0, [])
    assert BuildResult.model_validate(result.model_dump(mode="json")) == result


def test_a_clarification_holds_one_to_three_questions_with_their_defaults() -> None:
    q = ClarifyingQuestion(question="Which area?", default="Deposits")
    assert Clarification(questions=[q], note="n", cost=COST).questions[0].default == "Deposits"
    with pytest.raises(ValueError):
        Clarification(questions=[q, q, q, q], note="n", cost=COST)
    with pytest.raises(ValueError):
        Clarification(questions=[], note="n", cost=COST)


def test_call_build_passes_only_what_a_first_version_builder_takes() -> None:
    seen: dict[str, Any] = {}

    class FirstVersion:
        def build(self, *, bank: str, owner: str, question: str, previous: DashboardSpec | None = None) -> BuildResult:
            seen.update(bank=bank, owner=owner, question=question, previous=previous)
            return BuildResult(spec=load_fixture("cauchy_customer_kpis.json"), note="old", cost=COST)

    result = call_build(
        FirstVersion(),
        bank="cauchy",
        owner="a@b.example",
        question="q",
        previous=None,
        answers=[Answer(question="Which?", answer="This")],
        may_ask=False,
        progress=lambda e: None,
        cancelled=lambda: False,
        allow_answer=False,
    )
    assert isinstance(result, BuildResult) and result.note == "old" and seen["owner"] == "a@b.example"


def test_call_build_hands_allow_answer_to_a_builder_that_takes_it_and_a_chat_answer_back() -> None:
    """CAU-2210: the third outcome, a chat answer, comes back through the same seam."""
    from bookdesk.api_types import GenieAnswer
    from bookdesk.dashboards.builder import ChatAnswer

    seen: dict[str, Any] = {}
    answer = GenieAnswer(
        question="q",
        sql="SELECT 1 AS n",
        summary="One.",
        rows=[{"n": 1}],
        provider="model",
        model="m",
        matched_question=None,
        note=None,
        suggestions=[],
    )

    class Third:
        def build(
            self,
            *,
            bank: str,
            owner: str,
            question: str,
            previous: DashboardSpec | None = None,
            answers: Sequence[Answer] = (),
            may_ask: bool = True,
            progress: Progress | None = None,
            cancelled: Callable[[], bool] | None = None,
            allow_answer: bool = True,
        ) -> BuildResult | Clarification | ChatAnswer:
            seen["allow_answer"] = allow_answer
            return ChatAnswer(answer=answer, reason="One figure.", note="n", cost=COST)

    result = call_build(Third(), bank="cauchy", owner="a@b.example", question="q", may_ask=True, allow_answer=False)
    assert isinstance(result, ChatAnswer) and result.answer.rows == [{"n": 1}] and seen == {"allow_answer": False}


def test_the_prepared_builder_takes_the_new_arguments_and_says_what_it_does() -> None:
    from bookdesk.banks import banks, okr_configs, query_catalog

    catalog = query_catalog()
    served = banks()
    builder = FixtureDashboardBuilder({k: b.dashboards for k, b in served.items()}, catalog, okr_configs(catalog))
    lines: list[BuildEvent] = []
    question = builder.suggestions("cauchy")[0]
    result = builder.build(bank="cauchy", owner="a@b.example", question=question, may_ask=True, progress=lines.append)
    assert result.review is None and result.rounds == 0
    assert lines[0].text == "Matching your question to the bank's prepared dashboards"
    assert lines[-1].text.startswith("Assembling ") and builder.kind == "prepared"
