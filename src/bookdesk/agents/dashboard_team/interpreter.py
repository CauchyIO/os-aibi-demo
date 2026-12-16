"""
The interpreter: the banker's request becomes a brief (purpose, audience, decision, and each metric with
its definition, window, unit, grain and comparison, mapped to the bank's key results and saved queries
where they exist), or, when the purpose or a metric is unclear and it may ask, at most three short
clarifying questions, each with the default it would otherwise assume. The engine checks that every
saved query and key result the brief names exists. The brief opens with the answer's form (CAU-2210): `answer`
when one figure, one short list or one short table answers the request, which Ask then answers in the chat;
`dashboard` otherwise. It is offered only when the build allows an answer.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from bookdesk.agents.dashboard_team.brief import Brief, QuestionsDraft, schema_of
from bookdesk.agents.dashboard_team.context import TeamContext
from bookdesk.agents.senior.drafts import validation_text
from bookdesk.agents.senior.loop import Budget, ToolOutcome, compact, run_loop
from bookdesk.dashboards.builder import Answer, ReviewFinding
from bookdesk.dashboards.spec import DashboardSpec
from bookdesk.model.tool_use import Effort, ToolSpec


class Interpreter:
    name = "interpreter"

    def __init__(self, effort: Effort | None = "low") -> None:
        self.effort = effort

    def system_prompt(self, ctx: TeamContext, may_ask: bool, allow_answer: bool = False) -> str:
        b = ctx.profile
        form = (
            "First decide the answer's form, in form and form_reason. form is answer when one figure, one short list "
            "or one short table answers the request (how many customers the bank has, the outflow in one month, "
            "which book has the highest delinquency): it is answered in the chat with one query and no dashboard is "
            "built, so the brief needs only that one metric. form is dashboard when the request needs several views, "
            "a trend with its drivers, a comparison over time, or a page to keep, refresh and schedule. form_reason is "
            "one line for the banker saying why."
            if allow_answer
            else "The banker wants a dashboard: form is dashboard."
        )
        ask = (
            "If the purpose or a metric is unclear (a request such as “how are we doing” names no subject, period "
            "or decision), call ask_questions instead: at most three short questions, each answerable in one line, "
            "each with the default you would otherwise assume. Ask only what changes the dashboard."
            if may_ask
            else "Do not ask: where the request is unclear, choose the most useful reading and write it in the "
            "brief's reading and assumptions."
        )
        return f"""You are the interpreter of a team that builds a dashboard for {b.bank_name} ({b.country}, {b.currency}) from a banker's request. The others are a SQL engineer, who writes one query per metric of your brief, a designer, who lays the dashboard out, and a reviewer. You write the brief; you never write SQL.

The data is synthetic and runs from {b.window_from} to {b.window_to}; the dashboard's data month is {ctx.as_of}, and each refresh moves it to the last closed month.

The bank's domains and their key results (the bank's OKRs):
{ctx.domains_text()}

The bank's saved queries (prefer them: name the one that answers a metric in saved_query):
{ctx.saved_queries_text()}

{form}

Write a brief with write_brief: the purpose (the question the dashboard answers), the audience, the decision it supports, and two to six metrics (one for an answer). A good dashboard answers the question first, then shows the drivers (beside an effect, its cause: for a rate move, the bank's rate, the market's and the policy rate), then the detail (a list of customers someone will call). Beside a flow or a level, its baseline (the same months a year earlier, or the months before an event). When the decision is a price (a rate to change, a tier to offer), include its economics as metrics: what the move earns or costs a year (the rate change on the balances it applies to) against what replacing the money that left would cost at the policy or market rate (interest_rates). The balance a group of customers still holds is read against what they held before the event, not against what they moved. In the reading and the assumptions, write months as a reader says them (September 2026), never as 2026-09.

Each metric: a definition in words, its window, its unit, its grain (month, category, snapshot or list), the comparison it is read against, the key result it is when it is one exactly (okr = {{domain, key_result}}), and the saved query that answers it when one does.

{ask}

The reading is for the banker: how you read the request, in one to three sentences, with any assumption and what the data cannot show."""

    def run(
        self,
        ctx: TeamContext,
        budget: Budget,
        question: str,
        answers: Sequence[Answer],
        may_ask: bool,
        previous: DashboardSpec | None,
        findings: Sequence[ReviewFinding] = (),
        brief: Brief | None = None,
        allow_answer: bool = False,
    ) -> Brief | QuestionsDraft:
        def write_brief(args: dict[str, Any]) -> ToolOutcome:
            try:
                drafted = Brief.model_validate(args)
            except ValidationError as err:
                return ToolOutcome(validation_text(err), error=True)
            problems: list[str] = []
            keys = [m.key for m in drafted.metrics]
            if len(set(keys)) != len(keys):
                problems.append("metric keys must be unique")
            for m in drafted.metrics:
                if m.saved_query is not None and m.saved_query not in ctx.queries:
                    problems.append(f"{m.key}: the bank has no saved query {m.saved_query}")
                if m.okr is not None and m.okr.key_result not in set(ctx.refs.okr_key_results.get(m.okr.domain, ())):
                    problems.append(f"{m.key}: no key result {m.okr.domain}/{m.okr.key_result}")
            if problems:
                return ToolOutcome("Fix these and write the brief again:\n" + "\n".join(problems), error=True)
            return ToolOutcome("Brief accepted.", done=True, value=drafted)

        def ask_questions(args: dict[str, Any]) -> ToolOutcome:
            try:
                drafted = QuestionsDraft.model_validate(args)
            except ValidationError as err:
                return ToolOutcome(validation_text(err), error=True)
            return ToolOutcome("Questions sent to the banker.", done=True, value=drafted)

        specs = [ToolSpec("write_brief", "Hand the brief to the SQL engineer and the designer.", schema_of(Brief))]
        tools = {"write_brief": write_brief}
        if may_ask:
            specs.append(
                ToolSpec(
                    "ask_questions",
                    "Ask the banker at most three short questions, each with its default, instead of a brief.",
                    schema_of(QuestionsDraft),
                )
            )
            tools["ask_questions"] = ask_questions
        opening = f"The banker asks: {question}"
        if answers:
            listed = "\n".join(f"- {a.question} {a.answer}" for a in answers)
            opening += f"\n\nThe banker's answers to your questions (a default where they chose it):\n{listed}"
        if previous is not None:
            opening = (
                f"The banker is changing this dashboard: {compact(_summary(previous))}\n\n{opening}\n"
                "Keep its metrics unless the change drops them."
            )
        if findings and brief is not None:
            listed = "\n".join(f"- {f.text}" for f in findings)
            opening += (
                f"\n\nYour brief was:\n{compact(brief.model_dump(mode='json', exclude_none=True))}\n\n"
                f"The reviewer sends it back for:\n{listed}\nWrite the brief again with write_brief."
            )
        result: Brief | QuestionsDraft = run_loop(
            name=self.name,
            model=ctx.model,
            system=self.system_prompt(ctx, may_ask, allow_answer),
            opening=opening,
            specs=specs,
            tools=tools,
            finish="write_brief",
            budget=budget,
            effort=self.effort,
        )
        return result  # the brief is the model's words, not data: it never joins the facts a title may cite


def _summary(spec: DashboardSpec) -> dict[str, Any]:
    return {
        "title": spec.title,
        "question": spec.question,
        "tiles": [{"title": t.title, "chart": t.chart, "query_key": t.query_key} for t in spec.tiles],
    }
