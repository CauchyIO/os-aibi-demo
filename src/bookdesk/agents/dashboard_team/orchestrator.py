"""
The team's orchestrator: a loop in code, so the routing is testable and the agents never call each other
(CAU-2184). The first round runs the interpreter, the SQL engineer, the designer and the reviewer. After
it, while the reviewer has findings, each round sends every finding to the agent that owns it, starting
from the earliest owner in that order, and reruns every agent downstream of it and the reviewer (a SQL
fix reruns the designer on the new results before the review). The number of rounds is not fixed
(Victor, 2026-10-20); the loop stops on

- a pass: no blocking finding left (advice still open ships beside the dashboard, each point having
  been sent back once with a round that blocking findings bought);
- the budget: the build's total or an agent's cap (tokens, tool calls, wall time) runs out;
- no progress: a blocking finding comes back after its owner has been sent it twice, or a round
  resolves none of the blocking findings it sent.


Without a pass a blocking finding is open, so the build fails and says which; with one, the dashboard
ships with its open advice shown. Every agent's run is an MLflow `AGENT` span inside its round's span, and every
step a status line through `progress`.

Before all of it the interpreter decides the answer's form (CAU-2210): a question one figure, one short list or
one short table answers goes to Ask (`GenieService`, the app's `ModelGenie`) and comes back as a `ChatAnswer`; no
other agent runs. `route` is that first step alone, for the recordings and their tests.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypeVar

import mlflow
from mlflow.entities import SpanType

from bookdesk.agents.dashboard_team.brief import Brief, MetricQuery, QuestionsDraft
from bookdesk.agents.dashboard_team.budget import AGENT_BUDGETS, TEAM, TeamAgent
from bookdesk.agents.dashboard_team.checks import PHRASES
from bookdesk.agents.dashboard_team.context import BuildQueryCache, TeamContext, read_arrivals
from bookdesk.agents.dashboard_team.designer import Design, Designer
from bookdesk.agents.dashboard_team.interpreter import Interpreter
from bookdesk.agents.dashboard_team.reviewer import Reviewer
from bookdesk.agents.dashboard_team.sql_engineer import SqlEngineer
from bookdesk.agents.senior.analyst import MAX_QUESTION_CHARS, _autolog
from bookdesk.agents.senior.book import BookCache
from bookdesk.agents.senior.domains import bank_domains
from bookdesk.agents.senior.drafts import Facts, bank_refs
from bookdesk.agents.senior.loop import Budget, BuildError
from bookdesk.agents.types import AgentDefinition
from bookdesk.dashboards.builder import (
    AGENT_TITLES,
    AgentCost,
    Answer,
    BuildCancelledError,
    BuildEvent,
    BuildResult,
    ChatAnswer,
    Clarification,
    ClarifyingQuestion,
    Progress,
    Review,
    ReviewFinding,
)
from bookdesk.dashboards.schedule import run_as_of
from bookdesk.dashboards.spec import BUILD_BUDGET, BuildBudget, DashboardSpec
from bookdesk.data.query_service import QueryService
from bookdesk.data.sql_files import QueryCatalog
from bookdesk.genie.genie_service import GenieService
from bookdesk.model.model_service import ModelService
from bookdesk.model.tool_use import ToolModel, as_tool_model
from bookdesk.okr.load import OkrConfigs
from bookdesk.profiles import PROFILES, ProfileKey, is_profile_key
from bookdesk.tracing import tag_trace

TEAM_AGENT = "dashboard_team"
ORDER: tuple[TeamAgent, ...] = ("interpreter", "sql_engineer", "designer")
MAX_SENDS = 2  # a finding back after its owner was sent it this many times is no progress
LAYOUT_CHECKS = {"title_length", "kpi_label_length", "category_labels", "too_many_tiles"}
T = TypeVar("T")


class TeamBuildError(BuildError):
    """The loop stopped with a blocking finding still open: nothing ships. The message is for the user."""


@dataclass
class _Reviewed:
    """The last state the reviewer judged: what ships when the loop stops."""

    brief: Brief
    queries: dict[str, MetricQuery]
    design: Design
    findings: list[ReviewFinding]
    summary: str


@dataclass(frozen=True)
class _Job:
    """What the build was asked: the same in every round."""

    question: str
    spec_question: str  # the dashboard's own question when editing, else the user's
    answers: Sequence[Answer]
    previous: DashboardSpec | None
    say: Callable[..., None]


@contextmanager
def _round_span(n: int) -> Iterator[Any]:
    with mlflow.start_span(name=f"round {n}", span_type=SpanType.CHAIN) as s:
        s.set_attributes({"round": n})
        yield s


@dataclass
class _Run:
    ctx: TeamContext
    total: Budget
    budgets: dict[TeamAgent, Budget]
    seconds: dict[str, float] = field(default_factory=lambda: dict.fromkeys(TEAM, 0.0))
    runs: dict[str, int] = field(default_factory=lambda: dict.fromkeys(TEAM, 0))

    def agent_costs(self) -> list[AgentCost]:
        return [
            AgentCost(
                agent=a,
                runs=self.runs[a],
                tool_calls=self.budgets[a].tool_calls,
                input_tokens=self.budgets[a].input_tokens,
                output_tokens=self.budgets[a].output_tokens,
                seconds=round(self.seconds[a], 1),
            )
            for a in TEAM
            if self.runs[a]
        ]


def _phrase(f: ReviewFinding) -> str:
    check = f.key.split(":", 1)[0]
    if check == "model":
        return f.topic or "a point from the review"
    return PHRASES.get(check, "a finding")


def role(agent: str) -> str:
    """The agent as a sentence names it: "the SQL engineer", "the designer"."""
    title = AGENT_TITLES[agent]
    return title if title.startswith("SQL") else title.lower()


def _joined(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def round_line(n: int, first: TeamAgent) -> str:
    """ "Round 2: the SQL engineer fixes what it was sent; the designer and reviewer run again"."""
    rest = [role(a) for a in (*ORDER[ORDER.index(first) + 1 :], "reviewer")]
    verb = "runs" if len(rest) == 1 else "run"
    return f"Round {n}: the {role(first)} fixes what it was sent; the {_joined(rest)} {verb} again"


def send_back_line(findings: Sequence[ReviewFinding], found: int | None = None) -> str:
    """ "Review: sending 2 of 3 points back: a unit to the SQL engineer and a title too long ... to the designer"."""
    parts: list[str] = []
    for owner in ORDER:
        mine = [f for f in findings if f.owner == owner]
        if not mine:
            continue
        phrases = list(dict.fromkeys(_phrase(f) for f in mine))
        parts.append(f"{_joined(phrases)} to the {role(owner)}")
    n = len(findings)
    total = found if found is not None and found > n else n
    counted = f"{n} of {total} points" if total > n else f"{n} {'point' if n == 1 else 'points'}"
    fix = sum(1 for f in findings if f.severity == "blocking")
    split = f" ({fix} to fix and {n - fix} advice)" if fix and n - fix else ""
    return f"Review: sending {counted} back{split}: " + "; ".join(parts)


def _is_budget(err: BuildError) -> bool:
    """The loop's budget refusals (`agents/senior/loop.py`), as against an agent that stopped or asked again."""
    text = str(err)
    return any(w in text for w in ("over its budget", "tool calls", "output tokens left", "seconds of"))


class DashboardTeam:
    """The `DashboardBuilder` with a model: four agents in a loop the orchestrator runs."""

    kind = "agent"

    def __init__(
        self,
        service: QueryService,
        model: ModelService,
        queries: QueryCatalog,
        okr: OkrConfigs,
        agents: Mapping[ProfileKey, Sequence[AgentDefinition]],
        limits: BuildBudget = BUILD_BUDGET,
        agent_limits: Mapping[TeamAgent, BuildBudget] = AGENT_BUDGETS,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
        genie: GenieService | None = None,
    ) -> None:
        self.service = service
        self.genie = genie  # answers a small question in the chat; without it every question builds
        self.model = model
        self.queries = queries
        self.okr = okr
        self.agents = agents
        self.limits = limits
        self.agent_limits = agent_limits
        self.clock = clock
        self.monotonic = monotonic
        self.books = BookCache(service)
        self._arrivals: dict[ProfileKey, dict[str, str]] = {}  # per bank, read once like the book's notes
        self.interpreter = Interpreter()
        self.sql_engineer = SqlEngineer()
        self.designer = Designer()
        self.reviewer = Reviewer()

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
        tool_model = self._checked(bank, question, previous)
        _autolog()
        with mlflow.start_span(name=TEAM_AGENT, span_type=SpanType.AGENT) as span:
            span.set_inputs(
                {"bank": bank, "question": question, "editing": previous is not None, "answers": len(answers)}
            )
            tag_trace(bank, TEAM_AGENT, owner)
            result = self._build(
                tool_model, bank, question, previous, answers, may_ask, progress, cancelled, allow_answer
            )
            span.set_outputs(_outputs(result))
            return result

    def route(
        self,
        *,
        bank: str,
        owner: str,
        question: str,
        answers: Sequence[Answer] = (),
        may_ask: bool = True,
        allow_answer: bool = True,
        progress: Progress | None = None,
    ) -> Brief | Clarification | ChatAnswer:
        """
        The build's first step alone: the interpreter's brief (a dashboard to build), its questions, or the chat
        answer when it chose one. The recordings of the routing questions are made and replayed through it.
        """
        tool_model = self._checked(bank, question, None)
        _autolog()
        with mlflow.start_span(name=TEAM_AGENT, span_type=SpanType.AGENT) as span:
            span.set_inputs({"bank": bank, "question": question, "route": True})
            tag_trace(bank, TEAM_AGENT, owner)
            run, say = self._run(tool_model, bank, question, progress, None)
            read = self._read(run, _Job(question, question, answers, None, say), bank, may_ask, allow_answer)
            if isinstance(read, Brief):
                span.set_outputs({"form": read.form, "form_reason": read.form_reason})
            else:
                span.set_outputs(_outputs(read))
            return read

    def _checked(self, bank: str, question: str, previous: DashboardSpec | None) -> ToolModel:
        tool_model = as_tool_model(self.model)
        if tool_model is None:
            raise BuildError(
                "No model is configured: the dashboard team needs one (MODEL_PROVIDER=databricks or ANTHROPIC_API_KEY)"
            )
        if not is_profile_key(bank):
            raise BuildError(f"Not a bank this app serves: {bank!r}")
        if not question.strip() or len(question) > MAX_QUESTION_CHARS:
            raise BuildError(f"A question is 1 to {MAX_QUESTION_CHARS} characters")
        if previous is not None and previous.profile != bank:
            raise BuildError("The dashboard being edited belongs to another bank")
        return tool_model

    def _context(
        self,
        model: ToolModel,
        bank: ProfileKey,
        question: str,
        emit: Callable[[BuildEvent], None],
        cancelled: Callable[[], bool] | None = None,
    ) -> TeamContext:
        profile = PROFILES[bank]
        queries = self.queries.for_bank(bank)
        okr = self.okr.get(bank)
        book = self.books.get(bank)
        if bank not in self._arrivals:
            self._arrivals[bank] = read_arrivals(self.service, bank, book)
        return TeamContext(
            profile=profile,
            service=BuildQueryCache(self.service),
            model=model,
            queries=queries,
            okr=okr,
            domains=bank_domains(okr, self.agents.get(bank, []), queries, list(book.columns)),
            book=book,
            refs=bank_refs(queries, okr),
            as_of=run_as_of(self.clock(), profile.window_to),
            clock=self.clock,
            facts=Facts([question]),
            emit=emit,
            stop=cancelled or (lambda: False),
            arrivals=dict(self._arrivals[bank]),
        )

    def _build(
        self,
        model: ToolModel,
        bank: ProfileKey,
        question: str,
        previous: DashboardSpec | None,
        answers: Sequence[Answer],
        may_ask: bool,
        progress: Progress | None,
        cancelled: Callable[[], bool] | None,
        allow_answer: bool = True,
    ) -> BuildResult | Clarification | ChatAnswer:
        run, say = self._run(model, bank, question, progress, cancelled)
        total = run.total
        spec_question = previous.question if previous is not None else question

        job = _Job(question, spec_question, answers, previous, say)

        # round 1: the interpreter decides the form (CAU-2210), then the SQL engineer, the designer and the reviewer
        round_no = 1
        with _round_span(1):
            read = self._read(run, job, bank, may_ask, allow_answer)
            if not isinstance(read, Brief):
                return read
            brief = read
            state = self._downstream(run, job, 1, brief, None, None, {}, rerun_sql=True)
        self._say_review(say, state.findings, 1)

        sends: Counter[str] = Counter()
        sent_advisories: set[str] = set()
        send_backs = 0
        stopped_by = "pass"
        stop_note = ""
        while True:
            blocking = [f for f in state.findings if f.severity == "blocking"]
            if not blocking:  # the reviewer passes the job; advice still open ships beside the dashboard
                stopped_by = "pass"
                break
            stuck = [f for f in blocking if sends[f.key] >= MAX_SENDS]
            if stuck:
                stopped_by, stop_note = "no_progress", f"{_phrase(stuck[0])} came back after two fixes"
                break
            # a round goes for what blocks; every finding not yet sent goes with it, advice once
            routable = [f for f in state.findings if f.severity == "blocking" or f.key not in sent_advisories]
            first = next(o for o in ORDER if any(f.owner == o for f in routable))
            say("reviewer", round_no, send_back_line(routable, len(state.findings)), "send_back")
            for f in routable:
                sends[f.key] += 1
                if f.severity == "advisory":
                    sent_advisories.add(f.key)
            send_backs += len(routable)
            round_no += 1
            say(first, round_no, round_line(round_no, first), "start")
            try:
                with _round_span(round_no):
                    after = self._rework(run, job, round_no, state, first, routable)
            except BuildError as err:
                stopped_by = "budget" if _is_budget(err) else "no_progress"
                stop_note = str(err).removeprefix(
                    "The build is over its budget: "
                )  # "the designer's budget: 219,854 ..."
                said = "The build budget ran out" if stopped_by == "budget" else "An agent could not finish its work"
                say("builder", round_no, f"{said} in round {round_no}", "warning")
                break
            self._say_review(say, after.findings, round_no)
            resolved = {f.key for f in blocking} - {f.key for f in after.findings}
            state = after
            if any(f.severity == "blocking" for f in state.findings) and not resolved:
                stopped_by, stop_note = "no_progress", "the round fixed none of the blocking findings it sent"
                break

        blocking = [f for f in state.findings if f.severity == "blocking"]
        if blocking:
            # what the dashboard would get wrong first; a title's length or a label's is the layout's, said last
            ordered = sorted(blocking, key=lambda f: f.key.split(":", 1)[0] in LAYOUT_CHECKS)
            listed = " ".join(f.text.rstrip(".") + "." for f in ordered[:3])
            say("builder", round_no, "Stopped with a blocking finding open; nothing to propose", "warning")
            raise TeamBuildError(
                f"The team stopped after {round_no} {'round' if round_no == 1 else 'rounds'} "
                f"({stop_note or stopped_by}) with {len(blocking)} blocking "
                f"{'finding' if len(blocking) == 1 else 'findings'} open: {listed}"
            )
        review = Review(
            verdict="passed" if not state.findings else "passed_with_advice",
            stopped_by=stopped_by,  # type: ignore[arg-type]
            summary=state.summary,
            open_findings=state.findings,
            send_backs=send_backs,
        )
        return BuildResult(
            spec=state.design.spec,
            note=state.brief.reading,
            cost=total.cost(),
            review=review,
            rounds=round_no,
            agents=run.agent_costs(),
        )

    def _run(
        self,
        model: ToolModel,
        bank: ProfileKey,
        question: str,
        progress: Progress | None,
        cancelled: Callable[[], bool] | None,
    ) -> tuple[_Run, Callable[..., None]]:
        """The build's budgets and context, and its status-line sink."""
        total = Budget(self.limits, clock=self.monotonic, stop=cancelled)

        def emit(event: BuildEvent) -> None:
            if progress is not None:
                progress(event.model_copy(update={"spent": total.cost()}))

        def say(agent: str, round_no: int, text: str, kind: str = "step") -> None:
            emit(BuildEvent(agent=agent, round=round_no, text=text, kind=kind))  # type: ignore[arg-type]

        run = _Run(
            ctx=self._context(model, bank, question, emit, cancelled),
            total=total,
            budgets={
                a: Budget(self.agent_limits[a], clock=self.monotonic, parent=total, name=f"the {role(a)}'s budget")
                for a in TEAM
            },
        )
        return run, say

    def _read(
        self, run: _Run, job: _Job, bank: ProfileKey, may_ask: bool, allow_answer: bool
    ) -> Brief | Clarification | ChatAnswer:
        """Round 1's interpreter: questions, a chat answer (when allowed and chosen), or the brief to build from."""
        allow = allow_answer and job.previous is None and self.genie is not None
        say = job.say
        say("interpreter", 1, "Reading your question", "start")
        read = self._agent(
            run,
            "interpreter",
            1,
            lambda b: self.interpreter.run(
                run.ctx, b, job.question, job.answers, may_ask, job.previous, allow_answer=allow
            ),
        )
        if isinstance(read, QuestionsDraft):
            n = len(read.questions)
            say("interpreter", 1, f"Asking {n} {'question' if n == 1 else 'questions'} before building", "done")
            return Clarification(
                questions=[ClarifyingQuestion(question=q.question, default=q.default) for q in read.questions],
                note=read.note,
                cost=run.total.cost(),
                agents=run.agent_costs(),
            )
        if allow and read.form == "answer":
            return self._answer(run, job, bank, read)
        n = len(read.metrics)
        say("interpreter", 1, f"Brief ready: {n} {'metric' if n == 1 else 'metrics'} for {read.audience}", "done")
        return read

    def _answer(self, run: _Run, job: _Job, bank: ProfileKey, brief: Brief) -> ChatAnswer:
        """Ask answers the question in the conversation: its SQL, rows and summary, as the Ask page gives them."""
        assert self.genie is not None
        reason = brief.form_reason or "One query answers it."
        job.say("interpreter", 1, f"Answering in the chat: {reason}", "done")
        if run.ctx.stop():
            raise BuildCancelledError("The build was cancelled")
        job.say("ask", 1, "Writing the query and running it", "start")
        asked = job.question
        if job.answers:  # what the banker said to the interpreter's questions belongs to the question
            asked += " (" + "; ".join(f"{a.question} {a.answer}" for a in job.answers) + ")"
        started = self.monotonic()
        answer = self.genie.ask(bank, asked).model_copy(update={"question": job.question})
        seconds = round(self.monotonic() - started, 1)
        n = len(answer.rows)
        job.say("ask", 1, f"Answered with {n} {'row' if n == 1 else 'rows'}" if answer.sql else "Answered", "done")
        return ChatAnswer(
            answer=answer,
            reason=reason,
            note=brief.reading,
            cost=run.total.cost(),
            agents=[
                *run.agent_costs(),
                AgentCost(agent="ask", runs=1, tool_calls=0, input_tokens=0, output_tokens=0, seconds=seconds),
            ],
        )

    def _agent(self, run: _Run, name: TeamAgent, n: int, work: Callable[[Budget], T]) -> T:
        """One agent's run in round `n`: its own MLflow span, its time and its budget."""
        with mlflow.start_span(name=name, span_type=SpanType.AGENT) as s:
            s.set_attributes({"round": n, "agent": name})
            started = self.monotonic()
            try:
                out = work(run.budgets[name])
                s.set_outputs({"tool_calls": run.budgets[name].tool_calls})
                if isinstance(out, Brief):  # the answer's form and why, in the trace (CAU-2210)
                    s.set_attributes({"form": out.form, "form_reason": out.form_reason or ""})
                return out
            finally:
                run.seconds[name] += self.monotonic() - started
                run.runs[name] += 1

    def _downstream(
        self,
        run: _Run,
        job: _Job,
        n: int,
        brief: Brief,
        queries: dict[str, MetricQuery] | None,
        design: Design | None,
        mine: Mapping[str, list[ReviewFinding]],
        rerun_sql: bool,
    ) -> _Reviewed:
        """The SQL engineer (when its work must change), the designer and the reviewer, in that order."""
        ctx = run.ctx
        if rerun_sql or queries is None:
            last_queries = queries
            queries = self._agent(
                run,
                "sql_engineer",
                n,
                lambda b: self.sql_engineer.run(ctx, b, brief, n, last_queries, mine.get("sql_engineer", ())),
            )
        done_queries = queries
        design = self._agent(
            run,
            "designer",
            n,
            lambda b: self.designer.run(
                ctx, b, brief, done_queries, job.spec_question, n, design, mine.get("designer", ())
            ),
        )
        done_design = design
        sent = [f for found in mine.values() for f in found]
        findings, summary, _ = self._agent(
            run,
            "reviewer",
            n,
            lambda b: self.reviewer.run(ctx, b, brief, done_queries, done_design, job.question, n, sent),
        )
        return _Reviewed(brief, done_queries, done_design, findings, summary)

    def _rework(
        self, run: _Run, job: _Job, n: int, state: _Reviewed, first: TeamAgent, routed: Sequence[ReviewFinding]
    ) -> _Reviewed:
        """Round `n`: every finding to its owner, from the earliest owner on, then every agent downstream of it."""
        mine: dict[str, list[ReviewFinding]] = {o: [f for f in routed if f.owner == o] for o in ORDER}
        if first == "interpreter":
            rewritten = self._agent(
                run,
                "interpreter",
                n,
                lambda b: self.interpreter.run(
                    run.ctx, b, job.question, job.answers, False, job.previous, mine["interpreter"], state.brief
                ),
            )
            if not isinstance(rewritten, Brief):  # may_ask is false: only a brief can come back
                raise BuildError("The interpreter asked again after its brief was sent back")
            job.say("interpreter", n, f"Brief rewritten: {len(rewritten.metrics)} metrics", "done")
            # a new brief: every query is written again
            return self._downstream(run, job, n, rewritten, None, state.design, mine, rerun_sql=True)
        return self._downstream(
            run, job, n, state.brief, state.queries, state.design, mine, rerun_sql=first == "sql_engineer"
        )

    @staticmethod
    def _say_review(say: Callable[..., None], findings: Sequence[ReviewFinding], round_no: int) -> None:
        """The round's verdict as it ships: what still blocks and what is advice, in one count."""
        blocking = sum(1 for f in findings if f.severity == "blocking")
        advice = len(findings) - blocking
        if not findings:
            say("reviewer", round_no, f"Round {round_no}: review passed", "review")
        elif not blocking:
            say(
                "reviewer",
                round_no,
                f"Round {round_no}: review passed, with {advice} {'point' if advice == 1 else 'points'} of advice",
                "review",
            )
        else:
            say(
                "reviewer",
                round_no,
                f"Round {round_no}: review found {len(findings)} {'point' if len(findings) == 1 else 'points'}: "
                f"{blocking} to fix, {advice} advice",
                "review",
            )


def _outputs(result: BuildResult | Clarification | ChatAnswer) -> dict[str, Any]:
    """What the team's span says it ended with."""
    outputs: dict[str, Any] = {
        "cost": result.cost.model_dump(),
        "agents": [a.model_dump() for a in result.agents],
    }
    if isinstance(result, BuildResult):
        outputs |= {
            "form": "dashboard",
            "title": result.spec.title,
            "tiles": [t.tile_id for t in result.spec.tiles],
            "rounds": result.rounds,
            "review": result.review.model_dump() if result.review else None,
        }
    elif isinstance(result, ChatAnswer):
        outputs |= {"form": "answer", "form_reason": result.reason, "sql": result.answer.sql}
    else:
        outputs["questions"] = [q.question for q in result.questions]
    return outputs


def team_from_banks(
    service: QueryService, model: ModelService, genie: GenieService | None = None, **options: Any
) -> DashboardTeam:
    """
    The team over every bank this process serves (`bookdesk/banks.py`). Its chat answers come from `genie`, or,
    when none is given, from a `ModelGenie` over the team's own model (the CLI, the tests, the replay).
    """
    from bookdesk.banks import banks, okr_configs, query_catalog
    from bookdesk.genie import CuratedGenie, ModelGenie

    catalog = query_catalog()
    served = banks()
    if genie is None:
        genie = ModelGenie(service, model, CuratedGenie(service, {key: b.questions for key, b in served.items()}))
    return DashboardTeam(
        service,
        model,
        catalog,
        okr_configs(catalog),
        {key: b.agents for key, b in served.items()},
        genie=genie,
        **options,
    )
