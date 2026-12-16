"""
POST /api/genie/ask { question, context? }, POST /api/genie/asks { question, context? }, GET /api/genie/asks/{id},
GET /api/genie/suggestions, GET /api/genie/answers/{id}, POST /api/genie/vote { traceId, choice }.

`/ask` answers with the app's own Ask, exactly as before; an optional `context`, the page the question was asked from
(CAU-2215, `PageContext`), goes to the prompts within its caps, and a context over them is refused with 400.
When the bank's comparison is on (CAU-2218, bookdesk/genie/compare.py) it adds `comparison` to the same answer and
starts Genie One's turn in the background, which `/answers/{id}` reads until it ends (no request waits for Genie One).
`/vote` records which answer the user found better as MLflow feedback on the comparison's trace.
`/asks` answers the same question in the background and `/asks/{id}` gives its steps so far, the SQL and the rows as
they arrive and the answer last, the same answer `/ask` gives (CAU-2224, bookdesk/genie/asks.py); the panel polls it.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, get_args

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from bookdesk.api_types import ComparedAnswer, GenieAnswer, PageContext, VoteChoice, VoteRecorded
from bookdesk.genie import GenieService
from bookdesk.genie.asks import AskRuns, TooManyAsksError
from bookdesk.genie.compare import AskComparison, record_vote
from bookdesk.routes.common import error, json_body, resolve_profile
from bookdesk.tracing import trace_user

log = logging.getLogger(__name__)

CHOICES: tuple[str, ...] = get_args(VoteChoice)


def _question(body: dict[str, Any] | None) -> tuple[str, PageContext | None] | JSONResponse:
    """The question and its page context from an Ask request, or the 400 that refuses it."""
    question = body.get("question") if body else None
    if not isinstance(question, str) or not 2 <= len(question) <= 500:
        return error(400, "A question between 2 and 500 characters is required")
    raw_context = body.get("context") if body else None
    context: PageContext | None = None
    if raw_context is not None:
        try:
            context = PageContext.model_validate(raw_context)
        except ValidationError as err:
            where = ", ".join(".".join(str(p) for p in e["loc"]) or "context" for e in err.errors()[:3])
            return error(400, f"The page context is too long or not in its shape ({where})")
    return question, context


def genie_router(genie: GenieService, compare: AskComparison | None = None, runs: AskRuns | None = None) -> APIRouter:
    router = APIRouter()
    runs = runs or AskRuns()

    @router.get("/suggestions")
    def suggestions(request: Request) -> dict[str, list[str]]:
        return {"suggestions": genie.suggestions(resolve_profile(request))}

    @router.post("/ask")
    async def ask(request: Request) -> JSONResponse:
        body = await json_body(request)
        asked = _question(body)
        if isinstance(asked, JSONResponse):
            return asked
        question, context = asked
        profile = resolve_profile(request, body)
        if compare is None or not compare.enabled(profile):
            try:
                answer = genie.ask(profile, question, context)
            except Exception:
                log.exception("Ask failed")
                return error(500, "Ask could not answer this question; the details are in the app log.")
            return JSONResponse(content=answer.model_dump(by_alias=True))
        try:
            # asyncio.to_thread runs it in a copy of this context: the identity and the user's token go along
            compared = await asyncio.to_thread(compare.ask, profile, question, context)
        except Exception:
            log.exception("Ask failed")
            return error(500, "Ask could not answer this question; the details are in the app log.")
        return JSONResponse(content=compared.model_dump(by_alias=True))

    @router.post("/asks")
    async def start_ask(request: Request) -> JSONResponse:
        """Starts the panel's question and returns at once (202) with its first step; `/asks/{id}` reads the rest."""
        body = await json_body(request)
        asked = _question(body)
        if isinstance(asked, JSONResponse):
            return asked
        question, context = asked
        profile = resolve_profile(request, body)

        def answer() -> GenieAnswer | ComparedAnswer:
            # the same Ask `/ask` runs, in the run's thread; its steps go to the run (bookdesk/genie/steps.py)
            if compare is None or not compare.enabled(profile):
                return genie.ask(profile, question, context)
            return compare.ask(profile, question, context)

        try:
            run = runs.start(profile, trace_user(), answer)
        except TooManyAsksError:
            return error(429, "Too many questions are being answered at once; ask again in a moment.")
        return JSONResponse(status_code=202, content=run.state().model_dump(by_alias=True))

    @router.get("/asks/{ask_id}")
    def ask_steps(ask_id: str, request: Request) -> JSONResponse:
        """The steps so far of a question `/asks` started; only for the user who asked, on that bank."""
        run = runs.get(ask_id, resolve_profile(request), trace_user())
        if run is None:
            return error(404, "No such question")
        return JSONResponse(content=run.state().model_dump(by_alias=True))

    @router.get("/answers/{answer_id}")
    def genie_answer(answer_id: str, request: Request) -> JSONResponse:
        """Genie One's side of a comparison, running until it ends; only for the user who asked, on that bank."""
        run = compare.answers.get(answer_id, resolve_profile(request), trace_user()) if compare else None
        if run is None:
            return error(404, "No such Genie One answer")
        return JSONResponse(content=run.state().model_dump(by_alias=True))

    @router.post("/vote")
    async def vote(request: Request) -> JSONResponse:
        body = await json_body(request)
        trace_id = body.get("traceId") if body else None
        choice = body.get("choice") if body else None
        if not isinstance(trace_id, str) or not 1 <= len(trace_id) <= 200 or any(c.isspace() for c in trace_id):
            return error(400, "The trace id of a compared answer is required")
        if choice not in CHOICES:
            return error(400, f"The choice must be one of {', '.join(CHOICES)}")
        profile = resolve_profile(request, body)
        try:
            record_vote(trace_id, choice, trace_user(), profile)
        except Exception:
            log.exception("Vote not recorded")
            return error(502, "The vote could not be recorded; the details are in the app log.")
        return JSONResponse(content=VoteRecorded(trace_id=trace_id, choice=choice).model_dump(by_alias=True))

    return router
