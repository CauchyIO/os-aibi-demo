"""The narrator with a fake model: the number guard and the failure path, no network."""

import logging

import pytest
from pydantic import BaseModel

from bookdesk.agents.narrator import Narrative, Narrator
from bookdesk.agents.types import FindingDraft, evidence
from bookdesk.banks import bank
from bookdesk.model import ModelError, ModelRequest, ModelResponse, StructuredResponse
from bookdesk.model.model_service import T

pytestmark = pytest.mark.unit


class FakeModel:
    provider = "anthropic"
    model = "fake-model"

    def __init__(self, explanation: str, proposal: str, fail: bool = False) -> None:
        self.reply = Narrative(explanation=explanation, proposal=proposal)
        self.fail = fail
        self.requests: list[ModelRequest] = []

    def complete(self, req: ModelRequest) -> ModelResponse:
        raise ModelError("not used")

    def complete_json(self, req: ModelRequest, schema: type[T]) -> StructuredResponse[T]:
        self.requests.append(req)
        if self.fail:
            raise ModelError("boom")
        value: BaseModel = schema.model_validate(self.reply.model_dump())
        return StructuredResponse(value=value, input_tokens=100, output_tokens=20)  # type: ignore[arg-type]


DRAFT = FindingDraft(
    severity="act",
    title="Savings lost € 8.631.958 a month",
    explanation="Net flow averaged € -8.631.958 a month.",
    proposal="Offer the 412 accounts a retention rate.",
    evidence=[evidence("Recent net flow per month", "€ -8.631.958"), evidence("Movers", "412")],
    rows=[{"customer_id": "C-000001", "moved_out": 12345.5}],
    query_keys=["outflow_summary"],
    as_of_month="2026-01",
)


def test_keeps_a_rewrite_that_uses_only_the_facts_and_counts_the_tokens() -> None:
    model = FakeModel("Savings lost € 8.631.958 a month; 412 accounts moved.", "Call the 412 movers this week.")
    narrator = Narrator(model)  # type: ignore[arg-type]
    out = narrator.narrate(bank("cauchy").agents[0], "cauchy", DRAFT)
    assert out is not None and out.proposal == "Call the 412 movers this week."
    assert narrator.authored_by == "fake-model"
    assert (narrator.calls, narrator.input_tokens, narrator.output_tokens) == (1, 100, 20)
    assert "Draft proposal: Offer the 412 accounts" in model.requests[0].user
    assert "12345.5" in model.requests[0].user  # the first rows are facts too


def test_rejects_a_rewrite_that_invents_a_figure(caplog: pytest.LogCaptureFixture) -> None:
    model = FakeModel("Savings lost € 9.000.000 a month.", "Spend € 50.000 on retention.")
    with caplog.at_level(logging.WARNING, logger="bookdesk.agents.narrator"):
        assert Narrator(model).narrate(bank("cauchy").agents[0], "cauchy", DRAFT) is None  # type: ignore[arg-type]
    assert "rewrite invented 9.000.000, 50.000" in caplog.text  # the guard, not the failure path


def test_keeps_the_rules_text_when_the_model_fails_or_is_off() -> None:
    assert Narrator(FakeModel("x", "y", fail=True)).narrate(bank("cauchy").agents[0], "cauchy", DRAFT) is None  # type: ignore[arg-type]
    off = FakeModel("x", "y")
    off.provider = "none"
    narrator = Narrator(off)  # type: ignore[arg-type]
    assert not narrator.enabled and narrator.authored_by == "rules"
    assert narrator.narrate(bank("cauchy").agents[0], "cauchy", DRAFT) is None
