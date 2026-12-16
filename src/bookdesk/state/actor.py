"""
Who is writing. Every row a user causes carries `owner_email`, taken from the signed-in user the
platform forwards (`X-Forwarded-Email`, kept per request by `bookdesk/identity.py`). Locally nothing
is forwarded, so the developer's address comes from `DEVELOPER_EMAIL` in `.env`. Inside Databricks
Apps (`DATABRICKS_APP_NAME` is set) a request without the header writes nothing: the app never
falls back to a made-up owner there.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from bookdesk.identity import current_identity

DEVELOPER_EMAIL = "DEVELOPER_EMAIL"


class NoActorError(Exception):
    """No address to write under; the write is refused."""


def normalise_email(address: str) -> str:
    return address.strip().lower()


def local_developer_email(env: Mapping[str, str] | None = None) -> str | None:
    """The developer's address from `.env`, outside Databricks Apps only."""
    e = os.environ if env is None else env
    if e.get("DATABRICKS_APP_NAME"):
        return None
    value = e.get(DEVELOPER_EMAIL, "").strip()
    return normalise_email(value) if value else None


def acting_email(env: Mapping[str, str] | None = None) -> str:
    """The address the current write is made under, or `NoActorError`."""
    identity = current_identity()
    if identity.email:
        return normalise_email(identity.email)
    local = local_developer_email(env)
    if local:
        return local
    e = os.environ if env is None else env
    if e.get("DATABRICKS_APP_NAME"):
        raise NoActorError("The request carries no X-Forwarded-Email; nothing is written without a signed-in user")
    raise NoActorError(f"Set {DEVELOPER_EMAIL} in .env to your address; locally it is the owner of what you save")
