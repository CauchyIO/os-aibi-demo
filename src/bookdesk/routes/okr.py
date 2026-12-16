"""
GET /api/okr                         the domains this bank carries, with their objectives
GET /api/okr/{domain}?as_of=2026-09  the key results evaluated as of a month (default: the window's end)
The shapes are `OkrDomainSummary[]` and `OkrDomainResult` in src/ui/types/okr-types.ts.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from bookdesk.data import QueryService
from bookdesk.jsonish import plain
from bookdesk.okr import OkrConfigs, domain_summaries, evaluate_domain
from bookdesk.profiles import PROFILES
from bookdesk.routes.common import error, resolve_profile

_MONTH = re.compile(r"[0-9]{4}-[0-9]{2}")


def okr_router(configs: OkrConfigs, service: QueryService) -> APIRouter:
    router = APIRouter()

    @router.get("")
    def summaries(request: Request) -> JSONResponse:
        return JSONResponse(content=domain_summaries(configs.get(resolve_profile(request))))

    @router.get("/{domain}")
    def domain_result(domain: str, request: Request) -> JSONResponse:
        profile = resolve_profile(request)
        config = configs.get(profile)
        found = next((d for d in config.domains if d.domain == domain), None) if config else None
        if config is None or found is None:
            return error(404, f"No OKR for domain '{domain}' at {PROFILES[profile].bank_name}")
        requested = request.query_params.get("as_of")
        as_of = requested if requested and _MONTH.fullmatch(requested) else PROFILES[profile].window_to
        result = evaluate_domain(
            config, found, as_of, lambda key, parameters: service.run_query(profile, key, parameters)
        )
        return JSONResponse(content=plain(result))

    return router
