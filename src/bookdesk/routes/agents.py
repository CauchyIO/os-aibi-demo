"""Agents and findings: list, run (optionally as of a month), inbox, status changes."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from bookdesk.agents import AgentRunner, BookDeskAgent
from bookdesk.routes.common import error, json_body, resolve_profile
from bookdesk.state import FindingsStore

_MONTH = re.compile(r"^\d{4}-\d{2}$")
_STATUSES = ("new", "acknowledged", "dismissed")


def agents_router(runner: AgentRunner, store: FindingsStore) -> APIRouter:
    router = APIRouter()
    # the same ResponsesAgent objects a job runs; the app runs them in-process (run_all does the same)
    agents = {a.key: BookDeskAgent(runner, a.key) for a in runner.agents}

    def as_of_from(body: dict[str, Any] | None) -> tuple[bool, str | None]:
        value = body.get("asOf") if body else None
        if value is None:
            return True, None
        if not isinstance(value, str) or not _MONTH.match(value):
            return False, None
        return True, value

    @router.get("")
    def list_agents() -> JSONResponse:
        return JSONResponse(content=[a.model_dump(by_alias=True) for a in runner.list()])

    @router.post("/run")
    async def run_all(request: Request) -> JSONResponse:
        body = await json_body(request)
        ok, as_of = as_of_from(body)
        if body is None or not ok:
            return error(400, "asOf must look like 2026-05")
        results = runner.run_all(resolve_profile(request, body), as_of)
        return JSONResponse(content=[r.model_dump(by_alias=True) for r in results])

    @router.post("/{agent_key}/run")
    async def run_one(agent_key: str, request: Request) -> JSONResponse:
        body = await json_body(request)
        ok, as_of = as_of_from(body)
        if body is None or not ok:
            return error(400, "asOf must look like 2026-05")
        agent = agents.get(agent_key)
        result = (
            agent.run(resolve_profile(request, body), as_of)
            if agent
            else runner.run(agent_key, resolve_profile(request, body), as_of)
        )
        return JSONResponse(content=result.model_dump(by_alias=True))

    @router.get("/findings")
    def list_findings(request: Request) -> JSONResponse:
        return JSONResponse(content=[f.model_dump(by_alias=True) for f in store.list(resolve_profile(request))])

    @router.get("/findings/{finding_id}")
    def get_finding(finding_id: str) -> JSONResponse:
        f = store.get(finding_id)
        return error(404, "No such finding") if f is None else JSONResponse(content=f.model_dump(by_alias=True))

    @router.patch("/findings/{finding_id}")
    async def set_status(finding_id: str, request: Request) -> JSONResponse:
        body = await json_body(request)
        status = body.get("status") if body else None
        if status not in _STATUSES:
            return error(400, "status must be new, acknowledged or dismissed")
        if not store.set_status(finding_id, status):
            return error(404, "No such finding")
        f = store.get(finding_id)
        return JSONResponse(content=f.model_dump(by_alias=True) if f else None)

    @router.delete("/findings")
    def clear(request: Request) -> dict[str, bool]:
        store.clear(resolve_profile(request))
        return {"ok": True}

    return router
