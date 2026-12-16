"""
The answer's form (CAU-2210): five questions, recorded once with `claude-sonnet-5-5` through
`python -m bookdesk.agents.dashboard_team --route --record`, replay turn by turn and statement by statement. Each
routes to the form fixed for it in `docs/stories/CAU-2210.md` before it was recorded: the form and its one-line
reason are in the brief the interpreter wrote and on its trace span. A chat answer is Ask's answer (SQL, rows,
summary under the number guard) and no other agent runs.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any

import mlflow
import pytest

from bookdesk.agents.dashboard_team import orchestrator
from bookdesk.agents.dashboard_team.brief import Brief
from bookdesk.agents.dashboard_team.replay import ReplayModel
from bookdesk.dashboards.builder import ChatAnswer

from .fakes import RECORDED, RecordedService, team

pytestmark = pytest.mark.unit

ROUTING = RECORDED / "routing"
# fixed before recording (the slice's table); never read from the recordings themselves
EXPECTED: dict[str, str] = {
    "cauchy_customers": "answer",
    "cauchy_savings_outflow_january": "answer",
    "cauchy_fraud_cost_september": "answer",
    "cauchy_deposit_outflow": "dashboard",
    "cauchy_fraud_cost_payment_accounts": "dashboard",
}
ANSWERS = sorted(k for k, v in EXPECTED.items() if v == "answer")


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((ROUTING / f"{name}.json").read_text(encoding="utf-8"))
    return data


class Spans:
    """Stands in for `mlflow.start_span` in the orchestrator and keeps every span's name and attributes."""

    def __init__(self) -> None:
        self.attributes: list[tuple[str, dict[str, Any]]] = []

    @contextmanager
    def __call__(self, name: str, span_type: Any = None) -> Any:
        kept: dict[str, Any] = {}
        self.attributes.append((name, kept))

        class Span:
            def set_attributes(self, values: dict[str, Any]) -> None:
                kept.update(values)

            def set_inputs(self, values: dict[str, Any]) -> None:
                pass

            def set_outputs(self, values: Any) -> None:
                if isinstance(values, dict):
                    kept.update({f"out.{k}": v for k, v in values.items()})

        yield Span()


def route(name: str, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, ReplayModel, RecordedService, Spans]:
    data = load(name)
    svc = RecordedService(data["statements"])
    model = ReplayModel(data["turns"], model=data["model"])
    spans = Spans()
    monkeypatch.setattr(mlflow, "start_span", spans)
    result = team(svc, model).route(bank=data["bank"], owner="cli@localhost", question=data["question"])
    return result, model, svc, spans


def test_the_five_routing_questions_are_the_slices() -> None:
    assert sorted(p.stem for p in ROUTING.glob("*.json")) == sorted(EXPECTED)
    banks = [load(n)["bank"] for n in ANSWERS]
    assert banks.count("cauchy") == 3
    assert all(load(n)["model"] == "claude-sonnet-5-5" for n in EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_the_recorded_question_routes_to_its_form(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    result, model, svc, spans = route(name, monkeypatch)
    expected = EXPECTED[name]
    # the brief the interpreter wrote: its form and its one-line reason
    briefs = [
        c["input"]
        for t in load(name)["turns"]
        for c in t.get("calls", [])
        if c["name"] == "write_brief" and Brief.model_validate(c["input"])
    ]
    assert briefs and briefs[-1]["form"] == expected and briefs[-1]["form_reason"].strip()
    # the interpreter's trace span says the same
    interpreter = [a for n, a in spans.attributes if n == "interpreter"]
    assert interpreter and interpreter[-1]["form"] == expected
    assert interpreter[-1]["form_reason"] == briefs[-1]["form_reason"].strip()
    assert model.done and svc.statements == []  # every recorded turn and statement replayed
    if expected == "dashboard":
        assert isinstance(result, Brief) and result.form == "dashboard"
    else:
        assert isinstance(result, ChatAnswer) and result.reason == briefs[-1]["form_reason"].strip()
        team_span = [a for n, a in spans.attributes if n == orchestrator.TEAM_AGENT][-1]
        assert team_span["out.form"] == "answer" and team_span["out.form_reason"] == result.reason


@pytest.mark.parametrize("name", ANSWERS)
def test_an_answer_recording_replays_into_the_chat_answer(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    result, _, _, _ = route(name, monkeypatch)
    assert isinstance(result, ChatAnswer)
    a = result.answer
    assert a.provider == "model" and a.model == "claude-sonnet-5-5" and a.question == load(name)["question"]
    assert a.sql.upper().startswith(("SELECT", "WITH")) and a.rows and a.summary
    assert {x.agent for x in result.agents} == {"interpreter", "ask"}  # no team build ran
    assert result.note  # the interpreter's reading


def test_the_whole_build_of_an_answer_question_is_the_chat_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    data = load("cauchy_fraud_cost_september")
    model = ReplayModel(data["turns"], model=data["model"])
    lines: list[str] = []
    result = team(RecordedService(data["statements"]), model).build(
        bank="cauchy", owner="cli@localhost", question=data["question"], progress=lambda e: lines.append(e.text)
    )
    assert isinstance(result, ChatAnswer) and model.done
    assert lines[0] == "Reading your question" and lines[1].startswith("Answering in the chat: ")
    n = len(result.answer.rows)
    assert lines[-1] == f"Answered with {n} row{'' if n == 1 else 's'}"


def test_a_recording_without_a_form_replays_as_a_dashboard() -> None:
    """The recordings before CAU-2210 wrote no form: their briefs read as dashboards and they build as before."""
    for name in ("cauchy_deposit_outflow.json",):
        data = json.loads((RECORDED / name).read_text(encoding="utf-8"))
        first = next(c["input"] for c in data["turns"][0]["calls"] if c["name"] == "write_brief")
        assert "form" not in first and Brief.model_validate(first).form == "dashboard"


def test_no_answer_when_the_build_does_not_allow_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """After "Make this a dashboard" the interpreter's answer form is not taken: the brief goes on to the team."""
    data = load("cauchy_customers")
    turns = [t for t in data["turns"] if t.get("kind", "converse") == "converse"]
    model = ReplayModel(turns, model=data["model"])
    svc = RecordedService(data["statements"])
    result = team(svc, model).route(bank="cauchy", owner="cli@localhost", question=data["question"], allow_answer=False)
    assert isinstance(result, Brief)
    # the prompt says a dashboard is wanted, and Ask was never asked (its schema statements are left unread)
    assert "The banker wants a dashboard: form is dashboard." in model.requests[0].system
    assert svc.statements


def test_no_answer_without_ask(monkeypatch: pytest.MonkeyPatch) -> None:
    data = load("cauchy_customers")
    turns = [t for t in data["turns"] if t.get("kind", "converse") == "converse"]
    built = team(RecordedService(data["statements"]), ReplayModel(turns, model=data["model"]))
    built.genie = None
    result = built.route(bank="cauchy", owner="cli@localhost", question=data["question"])
    assert isinstance(result, Brief)
