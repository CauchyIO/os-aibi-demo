"""
/api/dashboards (CAU-2163): the user's dashboards, the conversation that builds them, and what the
owner does with one (refresh, schedule, share, edit, restore, delete). Every route reads and writes
through `DashboardStore`, which checks owner or shared-with: a dashboard the reader may not see is
404, a viewer's write is 403, and a request with no identity (no `X-Forwarded-Email` on Databricks,
no `DEVELOPER_EMAIL` locally) is 401 and writes nothing. The bank is the request's
(`resolve_profile`), so a dashboard of the other bank reads as absent.

No route accepts a specification or SQL from the browser: the builder's proposal is kept in the
conversation (`chat_messages`), previewed from there, and saved from there.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from zoneinfo import available_timezones

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from bookdesk.api_types import GenieAnswer
from bookdesk.dashboards.builder import (
    AgentCost,
    Answer,
    AnyDashboardBuilder,
    BuildCost,
    BuildResult,
    Review,
    call_build,
)
from bookdesk.dashboards.builds import BuildAlreadyRunningError, BuildRunner, TooManyBuildsError, outcome_of
from bookdesk.dashboards.refresh import refresh_dashboard, run_tile
from bookdesk.dashboards.schedule import ScheduleInput, run_as_of
from bookdesk.dashboards.spec import BUILD_BUDGET, DashboardSpec, parse_spec
from bookdesk.dashboards.wire import (
    BuilderKind,
    BuilderSetup,
    BuildEventView,
    BuildView,
    ChatAnswerView,
    ClarificationView,
    ClarifyingQuestionView,
    ConversationMessage,
    ConversationView,
    Proposal,
    Refusal,
    agent_title,
    cost_view,
    dashboard_view,
    list_item,
    proposal_view,
    schedule_view,
    version_view,
)
from bookdesk.data.query_service import QueryService
from bookdesk.data.sql_files import QueryCatalog
from bookdesk.genie.model_genie import NO_ROWS
from bookdesk.model import ModelService
from bookdesk.okr.load import OkrConfigs
from bookdesk.profiles import PROFILES, ProfileKey
from bookdesk.routes.common import error, json_body, resolve_profile
from bookdesk.state.actor import NoActorError, acting_email
from bookdesk.state.build_store import STALE_TEXT, BuildNotFoundError, BuildRow, BuildStore
from bookdesk.state.dashboard_store import ChatMessage, DashboardNotFoundError, DashboardStore, NotOwnerError

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ID = re.compile(r"^[0-9a-f]{32}$")
MAX_SHARES = 50
TIMEZONES = sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/")))


def _content_dict(content: Any) -> dict[str, Any]:
    return content if isinstance(content, dict) else {}


def _answer_failed(answer: dict[str, Any]) -> bool:
    """
    A chat answer whose query ran and left nothing to show (CAU-2210): beside Ask's line for an empty result
    (`NO_ROWS`), any summary over a query with no rows means the query failed, or the model's corrected query could
    not be read.
    """
    return bool(answer.get("sql")) and not answer.get("rows") and answer.get("summary") != NO_ROWS


def _message_text(m: ChatMessage) -> str:
    """What the conversation shows for a message: a proposal by its title (its note sits on the proposal itself)."""
    c = _content_dict(m.content)
    if c.get("kind") == "proposal":
        title = _content_dict(c.get("spec")).get("title", "")
        return f"Proposed “{title}”."
    if c.get("kind") == "clarification":
        n = len(c.get("questions") or [])
        return f"Asked {n} {'question' if n == 1 else 'questions'} before building."
    if c.get("kind") == "answer":
        answer = _content_dict(c.get("answer"))
        # a failed query's error is shown once, on the answer itself
        return (
            "The query failed, so there is no answer." if _answer_failed(answer) else str(answer.get("summary") or "")
        )
    return str(c.get("text") or "")


def dashboards_router(
    store: DashboardStore,
    service: QueryService,
    builder: Callable[[], AnyDashboardBuilder],
    queries: QueryCatalog,
    okr: OkrConfigs,
    model: ModelService,
    suggestions: Callable[[ProfileKey], list[str]],
    builds: BuildStore,
    runner: BuildRunner,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> APIRouter:
    """`builder` returns the app context's current builder, so the session can swap it without a new router."""
    router = APIRouter()

    def guarded(work: Callable[[], Response]) -> Response:
        """The store's refusals as the client's error shape."""
        try:
            return work()
        except NoActorError as err:
            return error(401, str(err))
        except DashboardNotFoundError:
            return error(404, "No such dashboard")
        except NotOwnerError:
            return error(403, "Only the owner can change this dashboard")
        except BuildNotFoundError:
            return error(404, "No such build")

    def ok(model_or_payload: Any, status: int = 200) -> JSONResponse:
        content = (
            model_or_payload.model_dump(by_alias=True) if hasattr(model_or_payload, "model_dump") else model_or_payload
        )
        return JSONResponse(status_code=status, content=content)

    def preview(bank: ProfileKey, spec: DashboardSpec) -> tuple[str, list[dict[str, Any]]]:
        """Every tile of a proposal run as of the month a refresh now would read; nothing is stored."""
        as_of = run_as_of(clock(), PROFILES[bank].window_to)
        return as_of, [run_tile(service, bank, t, as_of, clock) for t in spec.tiles]

    def last_proposal(messages: list[ChatMessage]) -> tuple[ChatMessage, BuildResult] | None:
        for m in reversed(messages):
            c = _content_dict(m.content)
            if m.role == "assistant" and c.get("kind") == "proposal":
                result = BuildResult(
                    spec=parse_spec(c["spec"]),
                    note=str(c.get("note", "")),
                    cost=BuildCost.model_validate(c["cost"]),
                    review=Review.model_validate(c["review"]) if c.get("review") else None,
                    rounds=int(c.get("rounds") or 0),
                    agents=[AgentCost.model_validate(a) for a in c.get("agents") or []],
                )
                return m, result
        return None

    def last_question(messages: list[ChatMessage]) -> str | None:
        for m in reversed(messages):
            c = _content_dict(m.content)
            if m.role == "user" and c.get("kind") == "question":
                return str(c.get("text") or "")
        return None

    def conversation_view(bank: ProfileKey, conversation_id: str, messages: list[ChatMessage]) -> ConversationView:
        owner = messages[0].owner_email if messages else None
        active = builds.running_in(bank, owner, conversation_id, say_stale) if owner else None
        if owner and active is None and messages[-1].role == "user":
            messages = store.conversation(bank, conversation_id, owner)  # a stale build may have just said so
        found = last_proposal(messages)
        proposal: Proposal | None = None
        if found is not None:
            message, result = found
            as_of, results = preview(bank, result.spec)
            build_id = _content_dict(message.content).get("build_id")
            proposal = proposal_view(result, queries, as_of, results, BUILD_BUDGET, build_id)
        dashboard_id = next((m.dashboard_id for m in messages if m.dashboard_id), None)
        last = next((m for m in reversed(messages) if m.role == "assistant"), None)
        last_content = _content_dict(last.content) if last else {}
        refusal = (
            Refusal(error=str(last_content.get("text", "")), suggestions=list(last_content.get("suggestions", [])))
            if last_content.get("kind") == "refusal"
            else None
        )
        # questions are open while they are the builder's last word and no answer followed them
        last_seq = messages[-1].seq if messages else 0
        clarification = (
            ClarificationView(
                note=str(last_content.get("note", "")),
                questions=[ClarifyingQuestionView.model_validate(q) for q in last_content.get("questions") or []],
                build_id=last_content.get("build_id"),
            )
            if last is not None and last_content.get("kind") == "clarification" and last.seq == last_seq
            else None
        )
        # a chat answer (CAU-2210) stays on the page while it is the conversation's last word
        answer = (
            ChatAnswerView(
                answer=GenieAnswer.model_validate(last_content.get("answer") or {}),
                reason=str(last_content.get("reason") or ""),
                seconds=float(_content_dict(last_content.get("cost")).get("seconds") or 0.0),
                failed=_answer_failed(_content_dict(last_content.get("answer"))),
                build_id=last_content.get("build_id"),
            )
            if last is not None and last_content.get("kind") == "answer" and last.seq == last_seq
            else None
        )
        return ConversationView(
            conversation_id=conversation_id,
            dashboard_id=dashboard_id,
            messages=[
                ConversationMessage(seq=m.seq, role=m.role, text=_message_text(m), created_at=m.created_at)
                for m in messages
                if m.role in ("user", "assistant")
            ],
            proposal=proposal,
            refusal=refusal,
            clarification=clarification,
            answer=answer,
            active_build_id=active.build_id if active else None,
            last_build_id=builds.latest_in(bank, owner, conversation_id) if owner else None,
        )

    def say_stale(row: BuildRow) -> None:
        """A build that stopped without a word (the app restarted): the conversation says so, once."""
        content = {"kind": "refusal", "text": STALE_TEXT}
        store.add_message(row.profile, row.conversation_id, "assistant", content, row.dashboard_id, row.owner_email)

    def build_view(row: BuildRow) -> BuildView:
        events = builds.events(row.build_id)
        started = datetime.fromisoformat(row.started_at.replace("Z", "+00:00"))
        ended = datetime.fromisoformat(row.finished_at.replace("Z", "+00:00")) if row.finished_at else clock()
        c = row.cost
        spent = BuildCost(
            tool_calls=int(c.get("tool_calls", 0)),
            input_tokens=int(c.get("input_tokens", 0)),
            output_tokens=int(c.get("output_tokens", 0)),
            seconds=float(c.get("seconds", 0.0)),
        )
        return BuildView(
            build_id=row.build_id,
            conversation_id=row.conversation_id,
            dashboard_id=row.dashboard_id,
            status=row.status,
            agent=row.agent,
            agent_title=agent_title(row.agent),
            round=row.round_no,
            events=[
                BuildEventView(
                    seq=e.seq,
                    at=e.created_at,
                    agent=e.agent,
                    agent_title=agent_title(e.agent) or e.agent,
                    round=e.round_no,
                    kind=e.kind,
                    text=e.line,
                )
                for e in events
            ],
            cost=cost_view(spent, BUILD_BUDGET),
            seconds=round(max((ended - started).total_seconds(), 0.0), 1),
            budget_seconds=BUILD_BUDGET.max_seconds,
            started_at=row.started_at,
            finished_at=row.finished_at,
            error=row.error,
        )

    def detail(bank: ProfileKey, dashboard_id: str) -> JSONResponse:
        d = store.get(bank, dashboard_id)
        runs = store.runs(bank, dashboard_id, limit=1)
        schedule = store.schedule(bank, dashboard_id)
        shares = store.shares(bank, dashboard_id) if d.role == "owner" else None
        return ok(dashboard_view(d, queries, runs[0] if runs else None, schedule, shares))

    # ---- setup and list ------------------------------------------------------------------------

    @router.get("/setup")
    def setup(request: Request) -> Response:
        bank = resolve_profile(request)
        config = okr.get(bank)
        zone = config.report.timezone if config and config.report else "UTC"
        try:
            me: str | None = acting_email()
        except NoActorError:
            me = None
        # "prepared" (no model), "agent" (the team of four) or "replay" (recorded builds on the laptop)
        found = getattr(builder(), "kind", "agent")
        kind: BuilderKind = "prepared" if found == "prepared" else "replay" if found == "replay" else "agent"
        return ok(
            BuilderSetup(
                builder=kind,
                model_configured=model.provider != "none" or kind == "replay",
                model=model.model if model.provider != "none" else None,
                suggestions=suggestions(bank),
                default_timezone=zone,
                timezones=TIMEZONES,
                me=me,
            )
        )

    @router.get("")
    def list_dashboards(request: Request) -> Response:
        bank = resolve_profile(request)
        return guarded(lambda: ok([list_item(s).model_dump(by_alias=True) for s in store.list_for(bank)]))

    # ---- the conversation ----------------------------------------------------------------------

    @router.post("/build")
    async def build(request: Request) -> Response:
        body = await json_body(request)
        if body is None:
            return error(400, "The body must be a JSON object")
        bank = resolve_profile(request, body)
        question = body.get("question")
        if not isinstance(question, str) or not 2 <= len(question.strip()) <= 500:
            return error(400, "A question between 2 and 500 characters is required")
        conversation_id = body.get("conversationId")
        dashboard_id = body.get("dashboardId")
        if conversation_id is not None and (not isinstance(conversation_id, str) or not _ID.match(conversation_id)):
            return error(400, "conversationId is not one this app made")
        if dashboard_id is not None and not isinstance(dashboard_id, str):
            return error(400, "dashboardId must be a string")

        def work() -> Response:
            actor = acting_email()
            previous: DashboardSpec | None = None
            if dashboard_id is not None:
                d = store.get(bank, dashboard_id, actor)
                if d.role != "owner":
                    raise NotOwnerError(dashboard_id)
                previous = d.spec
            cid = conversation_id or uuid.uuid4().hex
            if conversation_id is not None and not store.conversation(bank, cid, actor):
                return error(404, "No such conversation")
            store.add_message(bank, cid, "user", {"kind": "question", "text": question.strip()}, dashboard_id, actor)
            current = builder()
            outcome = outcome_of(
                bank,
                lambda: call_build(
                    current, bank=bank, owner=actor, question=question.strip(), previous=previous, may_ask=False
                ),
            )
            store.add_message(bank, cid, "assistant", outcome.content, dashboard_id, actor)
            if outcome.status == "failed" and outcome.content.get("suggestions") is None:
                return error(500, outcome.error or "The builder failed")
            return ok(conversation_view(bank, cid, store.conversation(bank, cid, actor)))

        return await run_in_threadpool(guarded, work)

    # ---- background builds (CAU-2184): start, poll, cancel ---------------------------------------

    @router.post("/builds")
    async def start_build(request: Request) -> Response:
        """
        Starts a build and returns at once (202): the build outlives the 120 s the Apps proxy gives a request.
        A new question, or the answers to the builder's questions (`answers`, one per question, empty for its
        default) or `assume: true` (every default) in the conversation that asked them; or `makeDashboard: true`
        after a chat answer (CAU-2210), which builds a dashboard for the conversation's last question.
        """
        body = await json_body(request)
        if body is None:
            return error(400, "The body must be a JSON object")
        bank = resolve_profile(request, body)
        conversation_id = body.get("conversationId")
        dashboard_id = body.get("dashboardId")
        answers_in = body.get("answers")
        assume = body.get("assume") is True
        make_dashboard = body.get("makeDashboard") is True
        if make_dashboard and (assume or answers_in is not None):
            return error(400, "makeDashboard takes no answers")
        if make_dashboard and conversation_id is None:
            return error(400, "makeDashboard needs the conversation of the answer")
        if conversation_id is not None and (not isinstance(conversation_id, str) or not _ID.match(conversation_id)):
            return error(400, "conversationId is not one this app made")
        if dashboard_id is not None and not isinstance(dashboard_id, str):
            return error(400, "dashboardId must be a string")
        replying = assume or answers_in is not None
        if answers_in is not None and (
            not isinstance(answers_in, list) or not all(isinstance(a, str) and len(a) <= 300 for a in answers_in)
        ):
            return error(400, "answers is a list of strings of at most 300 characters")
        question = body.get("question")
        if (
            not replying
            and not make_dashboard
            and (not isinstance(question, str) or not 2 <= len(question.strip()) <= 500)
        ):
            return error(400, "A question between 2 and 500 characters is required")

        def work() -> Response:
            actor = acting_email()
            previous: DashboardSpec | None = None
            if dashboard_id is not None:
                d = store.get(bank, dashboard_id, actor)
                if d.role != "owner":
                    raise NotOwnerError(dashboard_id)
                previous = d.spec
            cid = conversation_id or uuid.uuid4().hex
            messages = store.conversation(bank, cid, actor) if conversation_id is not None else []
            if conversation_id is not None and not messages:
                return error(404, "No such conversation")
            if builds.running_in(bank, actor, cid) is not None:
                return error(409, "A build is already running in this conversation")
            answers: list[Answer] = []
            if replying:
                view = conversation_view(bank, cid, messages)
                asked = view.clarification
                text = last_question(messages)
                if asked is None or text is None:
                    return error(409, "The builder asked nothing to answer in this conversation")
                given = [] if assume else list(answers_in or [])
                answers = [
                    Answer(question=q.question, answer=(given[i].strip() if i < len(given) else "") or q.default)
                    for i, q in enumerate(asked.questions)
                ]
                said = "Build with these assumptions." if assume else " ".join(a.answer for a in answers)
                message: dict[str, Any] = {"kind": "answers", "text": said[:500]}
                asked_question = text
            elif make_dashboard:
                text = last_question(messages)
                last = messages[-1] if messages else None
                if last is None or last.role != "assistant" or _content_dict(last.content).get("kind") != "answer":
                    return error(409, "The last reply in this conversation is not a chat answer")
                if text is None:
                    return error(409, "The last reply in this conversation is not a chat answer")
                message = {"kind": "make_dashboard", "text": "Make this a dashboard."}
                asked_question = text
            else:
                asked_question = str(question).strip()
                message = {"kind": "question", "text": asked_question}
            # the build is claimed before the conversation takes the message: a refused start (capacity, or a build
            # another request started a moment ago) leaves the conversation as it was (CAU-2203, OA-154)
            try:
                row = runner.claim(bank, actor, cid, dashboard_id)
            except TooManyBuildsError as busy:
                return error(429, str(busy))
            except BuildAlreadyRunningError:
                return error(409, "A build is already running in this conversation")
            try:
                store.add_message(bank, cid, "user", message, dashboard_id, actor)
            except Exception:
                runner.release(row, "The conversation could not take the message")
                raise
            runner.launch(
                row,
                owner=actor,
                question=asked_question,
                previous=previous,
                answers=answers,
                may_ask=not replying,
                allow_answer=not make_dashboard,  # the user asked for a dashboard: the team builds one
            )
            return ok({"buildId": row.build_id, "conversationId": cid, "status": row.status}, status=202)

        return await run_in_threadpool(guarded, work)

    @router.get("/builds/{build_id}")
    def get_build(build_id: str, request: Request) -> Response:
        bank = resolve_profile(request)

        def work() -> Response:
            return ok(build_view(builds.get(bank, build_id, acting_email(), say_stale)))

        return guarded(work)

    @router.post("/builds/{build_id}/cancel")
    def cancel_build(build_id: str, request: Request) -> Response:
        bank = resolve_profile(request)

        def work() -> Response:
            actor = acting_email()
            row = builds.cancel(bank, build_id, actor)
            if row.status == "cancelled":
                messages = store.conversation(bank, row.conversation_id, actor)
                last = messages[-1] if messages else None
                if last is None or _content_dict(last.content).get("kind") != "cancelled":
                    store.add_message(
                        bank,
                        row.conversation_id,
                        "assistant",
                        {"kind": "cancelled", "text": "You cancelled the build; nothing was proposed."},
                        row.dashboard_id,
                        actor,
                    )
            return ok(build_view(row))

        return guarded(work)

    @router.get("/conversations/{conversation_id}")
    def conversation(conversation_id: str, request: Request) -> Response:
        bank = resolve_profile(request)

        def work() -> Response:
            messages = store.conversation(bank, conversation_id)  # someone else's reads as empty
            if not messages:
                return error(404, "No such conversation")
            return ok(conversation_view(bank, conversation_id, messages))

        return guarded(work)

    def kept_proposal(bank: ProfileKey, conversation_id: Any, actor: str) -> tuple[ChatMessage, BuildResult] | Response:
        if not isinstance(conversation_id, str):
            return error(400, "conversationId is required")
        messages = store.conversation(bank, conversation_id, actor)
        found = last_proposal(messages)
        if found is None:
            return error(404, "No proposal to keep in this conversation")
        proposal_seq = found[0].seq
        if any(
            m.role == "tool" and _content_dict(m.content).get("kind") == "kept" and m.seq > proposal_seq
            for m in messages
        ):
            return error(409, "This proposal is already kept")
        return found

    @router.post("")
    async def keep(request: Request) -> Response:
        body = await json_body(request)
        if body is None:
            return error(400, "The body must be a JSON object")
        bank = resolve_profile(request, body)

        def work() -> Response:
            actor = acting_email()
            found = kept_proposal(bank, body.get("conversationId"), actor)
            if isinstance(found, Response):
                return found
            message, result = found
            if message.dashboard_id is not None:
                return error(409, "This conversation edits a saved dashboard; save it there")
            d = store.create(result.spec, "agent", note="Kept from the conversation", actor=actor)
            refresh_dashboard(store, service, bank, d.dashboard_id, "build", actor, clock)
            store.add_message(
                bank, message.conversation_id, "tool", {"kind": "kept", "version": 1}, d.dashboard_id, actor
            )
            return detail(bank, d.dashboard_id)

        return guarded(work)

    # ---- one dashboard -------------------------------------------------------------------------

    @router.get("/{dashboard_id}")
    def get_dashboard(dashboard_id: str, request: Request) -> Response:
        bank = resolve_profile(request)
        return guarded(lambda: detail(bank, dashboard_id))

    @router.put("/{dashboard_id}")
    async def save(dashboard_id: str, request: Request) -> Response:
        body = await json_body(request)
        if body is None:
            return error(400, "The body must be a JSON object")
        bank = resolve_profile(request, body)

        def work() -> Response:
            actor = acting_email()
            before = store.get(bank, dashboard_id, actor)
            if before.role != "owner":
                raise NotOwnerError(dashboard_id)
            found = kept_proposal(bank, body.get("conversationId"), actor)
            if isinstance(found, Response):
                return found
            message, result = found
            if message.dashboard_id != dashboard_id:
                return error(409, "This conversation does not edit this dashboard")
            after = store.save_version(
                dashboard_id, result.spec, "agent", note="Changed in the conversation", actor=actor
            )
            if after.current_version != before.current_version:
                refresh_dashboard(store, service, bank, dashboard_id, "build", actor, clock)
            store.add_message(
                bank,
                message.conversation_id,
                "tool",
                {"kind": "kept", "version": after.current_version},
                dashboard_id,
                actor,
            )
            return detail(bank, dashboard_id)

        return guarded(work)

    @router.delete("/{dashboard_id}")
    def archive(dashboard_id: str, request: Request) -> Response:
        bank = resolve_profile(request)

        def work() -> Response:
            store.archive(bank, dashboard_id)
            return ok({"ok": True})

        return guarded(work)

    @router.post("/{dashboard_id}/refresh")
    def refresh(dashboard_id: str, request: Request) -> Response:
        bank = resolve_profile(request)

        def work() -> Response:
            actor = acting_email()
            refresh_dashboard(store, service, bank, dashboard_id, "manual", actor, clock)
            return detail(bank, dashboard_id)

        return guarded(work)

    @router.get("/{dashboard_id}/versions")
    def versions(dashboard_id: str, request: Request) -> Response:
        bank = resolve_profile(request)

        def work() -> Response:
            d = store.get(bank, dashboard_id)
            return ok(
                [
                    version_view(v, d.current_version).model_dump(by_alias=True)
                    for v in store.versions(bank, dashboard_id)
                ]
            )

        return guarded(work)

    @router.post("/{dashboard_id}/versions/{version}/restore")
    def restore(dashboard_id: str, version: int, request: Request) -> Response:
        bank = resolve_profile(request)

        def work() -> Response:
            actor = acting_email()
            before = store.get(bank, dashboard_id, actor)
            if before.role != "owner":
                raise NotOwnerError(dashboard_id)
            wanted = next((v for v in store.versions(bank, dashboard_id, actor) if v.version == version), None)
            if wanted is None:
                return error(404, "No such version")
            after = store.save_version(
                dashboard_id, wanted.spec, "user", note=f"Restored version {version}", actor=actor
            )
            if after.current_version != before.current_version:
                refresh_dashboard(store, service, bank, dashboard_id, "build", actor, clock)
            return detail(bank, dashboard_id)

        return guarded(work)

    @router.put("/{dashboard_id}/shares")
    async def share(dashboard_id: str, request: Request) -> Response:
        body = await json_body(request)
        if body is None:
            return error(400, "The body must be a JSON object")
        bank = resolve_profile(request, body)
        people = body.get("people", [])
        everyone = body.get("everyone", False)
        if not isinstance(people, list) or not isinstance(everyone, bool) or len(people) > MAX_SHARES:
            return error(400, f"people is a list of at most {MAX_SHARES} addresses and everyone a boolean")
        bad = [p for p in people if not isinstance(p, str) or not _EMAIL.match(p.strip())]
        if bad:
            return error(400, f"Not an email address: {bad[0]}")

        def work() -> Response:
            store.share(bank, dashboard_id, [*people, *(["*"] if everyone else [])])
            return detail(bank, dashboard_id)

        return guarded(work)

    @router.put("/{dashboard_id}/schedule")
    async def set_schedule(dashboard_id: str, request: Request) -> Response:
        body = await json_body(request)
        if body is None:
            return error(400, "The body must be a JSON object")
        bank = resolve_profile(request, body)
        try:
            rule = ScheduleInput.model_validate(
                {
                    "frequency": body.get("frequency"),
                    "weekday": body.get("weekday"),
                    "day_of_month": body.get("dayOfMonth"),
                    "time_of_day": body.get("timeOfDay"),
                    "timezone": body.get("timezone"),
                    "recipients": body.get("recipients"),
                }
            )
        except ValidationError as err:
            first = err.errors()[0]
            where = ".".join(str(p) for p in first.get("loc", ()))
            return error(400, f"{where + ': ' if where else ''}{first.get('msg', 'invalid schedule')}")

        def work() -> Response:
            saved = store.set_schedule(bank, dashboard_id, rule)
            return ok(schedule_view(saved, owner=True))

        return guarded(work)

    @router.delete("/{dashboard_id}/schedule")
    def stop_schedule(dashboard_id: str, request: Request) -> Response:
        bank = resolve_profile(request)

        def work() -> Response:
            store.stop_schedule(bank, dashboard_id)
            return ok({"ok": True})

        return guarded(work)

    return router
