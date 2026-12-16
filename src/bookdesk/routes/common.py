"""What every route shares: which bank a request is about, and the error shape the client reads."""

from __future__ import annotations

import os
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from bookdesk.profiles import PROFILE_KEYS, ProfileKey, is_profile_key


def pinned_profile() -> ProfileKey | None:
    """One deployed app serves one bank: BANK_PROFILE pins the server and the header is ignored."""
    value = os.environ.get("BANK_PROFILE")
    return value if is_profile_key(value) else None


def resolve_profile(
    request: Request, body: dict[str, Any] | None = None, fallback: ProfileKey | None = None
) -> ProfileKey:
    """The pinned bank; else the header, the body or the query names one; else the first bank served."""
    pinned = pinned_profile()
    if pinned:
        return pinned
    header = request.headers.get("x-bank-profile")
    from_body = body.get("profile") if isinstance(body, dict) else None
    from_query = request.query_params.get("profile")
    for candidate in (header, from_body, from_query):
        if is_profile_key(candidate):
            return candidate
    return fallback if fallback is not None else PROFILE_KEYS[0]


def error(status: int, message: str, detail: str | None = None) -> JSONResponse:
    payload: dict[str, str] = {"error": message}
    if detail is not None:
        payload["detail"] = detail
    return JSONResponse(status_code=status, content=payload)


async def json_body(request: Request) -> dict[str, Any] | None:
    """The request body as a dict, {} when empty, None when it is not a JSON object."""
    raw = await request.body()
    if not raw.strip():
        return {}
    try:
        parsed = await request.json()
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None
