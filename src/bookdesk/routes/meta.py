"""/api/profiles and /api/whoami: which banks exist, and who is asking."""

from __future__ import annotations

import getpass
from typing import Any

from fastapi import APIRouter

from bookdesk.api_types import WhoAmI
from bookdesk.identity import current_identity
from bookdesk.profiles import PROFILES
from bookdesk.routes.common import pinned_profile
from bookdesk.state.actor import local_developer_email


def meta_router() -> APIRouter:
    router = APIRouter()

    @router.get("/profiles")
    def profiles() -> list[dict[str, Any]]:
        # a pinned server has one bank; locally both are listed
        pinned = pinned_profile()
        return [PROFILES[pinned].to_wire()] if pinned else [p.to_wire() for p in PROFILES.values()]

    @router.get("/whoami")
    def whoami() -> WhoAmI:
        # Databricks Apps forward the signed-in user (bookdesk/identity.py); locally nothing is forwarded.
        identity = current_identity()
        if identity.email:
            return WhoAmI(
                user=identity.user or identity.email,
                email=identity.email,
                execution_identity=identity.execution_identity,
                source="databricks",
            )
        # locally the developer's address from .env (DEVELOPER_EMAIL) is the owner of what they save
        name = getpass.getuser()
        email = local_developer_email() or f"{name}@local"
        return WhoAmI(user=name, email=email, execution_identity=identity.execution_identity, source="local")

    return router
