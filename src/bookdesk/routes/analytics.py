"""
POST /api/analytics/query/{query_key}  { parameters?, profile? }
Same path and request body as AppKit's analytics plugin, so the client hook is a drop-in. The
bank profile comes from the `x-bank-profile` header or the body; a pinned server ignores both.
"""

from __future__ import annotations

import re
import time
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from bookdesk.api_types import QueryResponse
from bookdesk.data import QueryError, QueryService
from bookdesk.routes.common import error, json_body, resolve_profile

_CLIENT_FAULT = re.compile(r"Unknown query|Missing parameter")


class QueryBody(BaseModel):
    parameters: dict[str, Any] | None = None
    profile: str | None = None
    format: str | None = None


def analytics_router(service: QueryService) -> APIRouter:
    router = APIRouter()

    @router.post("/query/{query_key}")
    async def query(query_key: str, request: Request) -> JSONResponse:
        body = await json_body(request)
        if body is None:
            return error(400, "Bad request", "The body must be a JSON object")
        try:
            parsed = QueryBody.model_validate(body)
        except ValidationError as err:
            return error(400, "Bad request", str(err))
        profile = resolve_profile(request, body)
        started = time.perf_counter()
        try:
            rows = service.run_query(profile, query_key, parsed.parameters or {})
        except QueryError as err:
            return error(400 if _CLIENT_FAULT.search(str(err)) else 500, str(err))
        payload = QueryResponse(
            query_key=query_key,
            rows=rows,
            row_count=len(rows),
            source=service.source,
            elapsed_ms=round((time.perf_counter() - started) * 1000),
        )
        return JSONResponse(content=payload.model_dump(by_alias=True))

    return router
