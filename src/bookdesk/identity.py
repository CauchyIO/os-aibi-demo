"""
Who is asking. Databricks Apps put the signed-in user's identity in `X-Forwarded-Email`,
`X-Forwarded-User` and `X-Forwarded-Preferred-Username`, and, when the app declares
`user_api_scopes`, their access token in `x-forwarded-access-token` (on-behalf-of). The app keeps
them for the request: the warehouse driver runs the user's queries with the token, the health
endpoint and `/api/whoami` report the identity, and the dashboards (CAU-2161) key on the email.
The service principal is what remains when no token is forwarded: the app's own state, the secret
read, a job. The token itself never leaves this module except into the SDK client.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextvars import ContextVar, Token
from dataclasses import dataclass

from bookdesk.api_types import IdentityInfo

TOKEN_HEADER = "x-forwarded-access-token"
EMAIL_HEADER = "x-forwarded-email"
USER_HEADER = "x-forwarded-user"
USERNAME_HEADER = "x-forwarded-preferred-username"

SERVICE_PRINCIPAL = "app service principal"
LOCAL_DEVELOPER = "local developer, read-only DuckDB"


@dataclass(frozen=True)
class Identity:
    email: str | None
    user: str | None
    on_behalf_of: bool  # the platform forwarded the user's token: their queries run as them

    @property
    def forwarded(self) -> bool:
        """The platform (or its local proxy) identified a user; locally nothing is forwarded."""
        return self.email is not None

    @property
    def execution_identity(self) -> str:
        if self.on_behalf_of and self.email:
            return f"on behalf of {self.email}"
        return SERVICE_PRINCIPAL if self.forwarded else LOCAL_DEVELOPER

    def to_wire(self) -> IdentityInfo:
        return IdentityInfo(email=self.email, user=self.user, on_behalf_of=self.on_behalf_of)


NOBODY = Identity(email=None, user=None, on_behalf_of=False)

_identity: ContextVar[Identity] = ContextVar("identity", default=NOBODY)


def read_identity(headers: Mapping[str, str]) -> tuple[Identity, str | None]:
    """The identity and the token from a request's headers (case-insensitive mapping, as Starlette's)."""
    email = headers.get(EMAIL_HEADER) or None
    user = headers.get(USERNAME_HEADER) or headers.get(USER_HEADER) or None
    token = headers.get(TOKEN_HEADER) or None
    return Identity(email=email, user=user, on_behalf_of=token is not None), token


def set_identity(identity: Identity) -> Token[Identity]:
    return _identity.set(identity)


def reset_identity(token: Token[Identity]) -> None:
    _identity.reset(token)


def current_identity() -> Identity:
    return _identity.get()
