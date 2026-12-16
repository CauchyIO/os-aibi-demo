"""CAU-2155 AC2 and AC6: the shared narrator writes a domain's paragraph for the OKR mail, and the
number guard rejects one with an invented figure (fixtures/okr-narratives.json); a fake model, no network."""

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from bookdesk.agents.narrator import OKR_NARRATIVE_WORDS, Narrator, okr_narrative_problems
from bookdesk.model import ModelError, ModelRequest, ModelResponse, NoModel, StructuredResponse
from bookdesk.model.model_service import T

pytestmark = pytest.mark.unit

CASES: dict[str, Any] = json.loads((Path(__file__).parent / "fixtures" / "okr-narratives.json").read_text("utf-8"))
FIGURES: str = CASES["figures"]
CONTEXT = (
    "Objective: savings above the pre-cut level.\nKR1 Savings net flow\n"
    "  Caveat: the ECB moved to 2.50% on 16 September 2026."
)


class FakeModel:
    provider = "anthropic"
    model = "fake-model"

    def __init__(self, narrative: str, fail: bool = False) -> None:
        self.narrative = narrative
        self.fail = fail
        self.requests: list[ModelRequest] = []

    def complete(self, req: ModelRequest) -> ModelResponse:
        raise ModelError("not used")

    def complete_json(self, req: ModelRequest, schema: type[T]) -> StructuredResponse[T]:
        self.requests.append(req)
        if self.fail:
            raise ModelError("boom")
        value: BaseModel = schema.model_validate({"narrative": self.narrative})
        return StructuredResponse(value=value, input_tokens=300, output_tokens=90)  # type: ignore[arg-type]


def narrate(model: Any) -> tuple[Narrator, str | None]:
    narrator = Narrator(model)
    return narrator, narrator.narrate_okr_domain("cauchy", "Deposits and margin", FIGURES, CONTEXT)


def test_the_guard_rejects_the_fixture_narrative_with_invented_figures() -> None:
    problems = okr_narrative_problems(CASES["invented"], FIGURES)
    assert problems == ["invented " + ", ".join(CASES["invented_numbers"])]
    assert okr_narrative_problems(CASES["honest"], FIGURES) == []


def test_the_guard_rejects_a_paragraph_over_the_word_limit_and_an_empty_one() -> None:
    words = len(CASES["too_long"].split())
    assert words > OKR_NARRATIVE_WORDS
    assert okr_narrative_problems(CASES["too_long"], FIGURES) == [f"{words} words, over {OKR_NARRATIVE_WORDS}"]
    assert okr_narrative_problems("  ", FIGURES) == ["empty"]


def test_a_number_from_the_context_is_not_a_figure() -> None:
    # the context's numbers are background: the guard checks against the figures block only
    assert okr_narrative_problems("The ECB moved to 2.50% in September.", FIGURES) == ["invented 2.50"]


def test_the_narrator_keeps_an_honest_paragraph_and_counts_the_call() -> None:
    model = FakeModel(CASES["honest"])
    narrator, text = narrate(model)
    assert text == CASES["honest"]
    assert (narrator.calls, narrator.input_tokens, narrator.output_tokens) == (1, 300, 90)
    request = model.requests[0]
    assert request.json and request.user.startswith("FIGURES\n" + FIGURES) and "CONTEXT\n" + CONTEXT in request.user
    assert "Cauchy Bank" in request.system and "Deposits and margin" in request.system


def test_the_narrator_returns_none_for_the_invented_fixture_and_logs_why(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        narrator, text = narrate(FakeModel(CASES["invented"]))
    assert text is None
    assert narrator.okr_rejection == "the model's paragraph used a number not in the figures"
    assert "invented 0,25, 550.000" in caplog.text and "keeping the rules text" in caplog.text


def test_the_narrator_returns_none_when_the_model_fails_or_is_off() -> None:
    narrator, text = narrate(FakeModel(CASES["honest"], fail=True))
    assert text is None and narrator.calls == 0 and narrator.okr_rejection == "the model call failed"
    narrator, text = narrate(NoModel())
    assert text is None and narrator.authored_by == "rules" and narrator.okr_rejection == "no model configured"


def test_whitespace_in_the_reply_is_folded() -> None:
    _, text = narrate(FakeModel("Deposits   and margin\nholds."))
    assert text == "Deposits and margin holds."
