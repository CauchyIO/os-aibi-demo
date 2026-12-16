"""
Recorded team builds: the tests replay each recorded live build turn by turn and statement by statement into
the same dashboard; the laptop's replay mode picks a recording by bank and question; the app takes the team
only with a model, the prepared builder without one, and replays only off Databricks.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bookdesk.agents.dashboard_team import DashboardTeam
from bookdesk.agents.dashboard_team.replay import REPLAY_ENV, ReplayModel, ReplayTeam, normalise
from bookdesk.agents.senior.loop import BuildError
from bookdesk.app import create_context, dashboard_builder
from bookdesk.dashboards.builder import Answer, BuildResult, ChatAnswer, Clarification
from bookdesk.dashboards.fixture_builder import FixtureDashboardBuilder
from bookdesk.model.tool_use import ToolRequest

from .fakes import CLOCK, RECORDED, RecordedService, recorded, recorded_turns, team

pytestmark = pytest.mark.unit


def replay(name: str) -> tuple[BuildResult | Clarification | ChatAnswer, dict[str, Any], RecordedService]:
    from ..senior.fakes import ReplayModel as Replayed

    data = recorded(name)
    svc = RecordedService(data["statements"])
    model = Replayed(recorded_turns(data))
    answers = [Answer(**a) for a in data.get("answers", [])]
    result = team(svc, model).build(
        bank=data["bank"], owner="cli@localhost", question=data["question"], answers=answers, may_ask=not answers
    )
    assert not model.turns, "every recorded turn is used"
    return result, data, svc


def test_the_recorded_unclear_request_asks_at_most_three_questions_with_defaults() -> None:
    result, _, _ = replay("cauchy_unclear.json")
    assert isinstance(result, Clarification) and 1 <= len(result.questions) <= 3
    assert all(q.default for q in result.questions)


def test_the_recorded_answered_request_builds_a_dashboard_that_passes() -> None:
    result, data, svc = replay("cauchy_unclear_answered.json")
    assert isinstance(result, BuildResult) and result.review is not None and result.review.stopped_by == "pass"
    assert svc.calls == len(data["statements"])


def test_the_recorded_acceptance_question_sends_work_back_and_passes() -> None:
    result, data, svc = replay("cauchy_deposit_outflow.json")
    assert isinstance(result, BuildResult) and result.review is not None
    assert result.rounds >= 2 and result.review.send_backs >= 1 and result.review.stopped_by == "pass"
    assert {a.agent for a in result.agents} == {"interpreter", "sql_engineer", "designer", "reviewer"}
    assert result.cost.seconds >= 0 and len(result.spec.tiles) >= 2
    assert svc.calls == len(data["statements"])


def test_replay_mode_picks_the_recording_by_bank_and_question(tmp_path: Path) -> None:
    made: list[ReplayModel] = []

    def make(model: ReplayModel) -> object:
        made.append(model)

        class Built:
            def build(self, **arguments: object) -> str:
                return "built"

        return Built()

    replay_team = ReplayTeam(RECORDED, make, pause=0)
    assert "Show me how we're doing" in replay_team.suggestions("cauchy")
    assert replay_team.build(bank="cauchy", question="Show me how we're doing!", answers=[]) == "built"
    with pytest.raises(BuildError, match="recorded builds only"):  # answers the recording never heard
        replay_team.build(
            bank="cauchy", question="show me how we're doing", answers=[Answer(question="Which?", answer="Fraud")]
        )
    assert len(made) == 1 and made[0].pause == 0
    with pytest.raises(BuildError, match="recorded builds only"):
        replay_team.build(bank="other", question="show me how we're doing", answers=[])
    assert normalise("Show me, how we're doing?") == "show me how we re doing"


def test_the_replay_model_hands_back_the_turns_in_order_and_stops_at_the_end() -> None:
    slept: list[float] = []
    model = ReplayModel(
        [{"calls": [{"name": "write_brief", "input": {}}], "input_tokens": 5}], pause=0.5, sleep=slept.append
    )
    req = ToolRequest(system="s", messages=[], tools=[])
    turn = model.converse(req)
    assert [c.name for c in turn.calls] == ["write_brief"] and turn.input_tokens == 5 and slept == [0.5]
    with pytest.raises(Exception, match="no more turns"):
        model.converse(req)


def test_the_app_takes_the_team_with_a_model_and_replays_only_off_databricks(tmp_path: Path) -> None:
    ctx = create_context(data_dir=tmp_path, state_db=tmp_path / "s.duckdb", reports_dir=tmp_path / "r")
    assert isinstance(ctx.dashboard_builder, FixtureDashboardBuilder)  # MODEL_PROVIDER=none
    from bookdesk.banks import banks

    served = banks()
    replaying = dashboard_builder(ctx.service, ctx.model, ctx.queries, ctx.okr, served, {REPLAY_ENV: str(RECORDED)})
    assert isinstance(replaying, ReplayTeam)
    on_apps = dashboard_builder(
        ctx.service, ctx.model, ctx.queries, ctx.okr, served, {REPLAY_ENV: str(RECORDED), "DATABRICKS_APP_PORT": "8000"}
    )
    assert isinstance(on_apps, FixtureDashboardBuilder)

    class ToolCapable:
        provider = "anthropic"
        model = "claude-sonnet-5-5"

        def converse(self, req: ToolRequest) -> object:
            raise AssertionError("no call")

    with_model = dashboard_builder(ctx.service, ToolCapable(), ctx.queries, ctx.okr, served, {})  # type: ignore[arg-type]
    assert isinstance(with_model, DashboardTeam)
    ctx.close()
    assert CLOCK.year == 2026


def test_the_replay_model_hands_back_asks_completions_in_their_place() -> None:
    """CAU-2210: a chat answer's recording holds Ask's SQL and summary as completion turns."""
    from bookdesk.genie.model_genie import SqlReply
    from bookdesk.model import ModelRequest

    model = ReplayModel(
        [
            {"calls": [{"name": "write_brief", "input": {}}]},
            {"kind": "complete_json", "calls": [], "value": {"sql": "SELECT 1", "note": "n"}, "input_tokens": 7},
            {"kind": "complete", "calls": [], "text": "One."},
        ]
    )
    req = ModelRequest(system="s", user="u")
    with pytest.raises(Exception, match="converse turn here, not complete"):
        model.complete(req)
    model.converse(ToolRequest(system="s", messages=[], tools=[]))
    reply = model.complete_json(req, SqlReply)
    assert reply.value == SqlReply(sql="SELECT 1", note="n") and reply.input_tokens == 7
    assert model.complete(req).text == "One." and model.done


def test_replay_mode_offers_whole_builds_only_and_replays_an_answer_only_where_allowed() -> None:
    made: list[ReplayModel] = []

    def make(model: ReplayModel) -> object:
        made.append(model)

        class Built:
            def build(self, **arguments: object) -> str:
                return "built"

        return Built()

    replay_team = ReplayTeam(RECORDED, make, pause=0)
    offered = replay_team.suggestions("cauchy")
    assert "How many customers do we have?" not in offered  # a chat answer is never a suggested dashboard
    assert "Show me deposit outflow by product since the rate cut, and which customers left" in offered
    assert len(offered) == len(set(offered))
    assert replay_team.build(bank="cauchy", question="How many customers do we have?", answers=[]) == "built"
    with pytest.raises(BuildError, match="recorded builds only"):  # "Make this a dashboard" on a replayed answer
        replay_team.build(bank="cauchy", question="How many customers do we have?", answers=[], allow_answer=False)
    with pytest.raises(BuildError, match="recorded builds only"):  # a brief alone never replays as a build
        replay_team.build(
            bank="other",
            question="What share of deposits is noninterest-bearing, and what does the book cost us?",
            answers=[],
        )
