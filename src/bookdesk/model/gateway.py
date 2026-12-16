"""
Databricks-hosted Claude through Unity Gateway (CAU-2386): the same `AnthropicModel` and Anthropic SDK, pointed
at the workspace's native Messages API, `<host>/ai-gateway/anthropic`, with the Unity Gateway model service
`system.ai.claude-sonnet-5-5` as the model (the `databricks-unity-gateway` skill, references/querying.md). The
credential is the Databricks SDK's: the app's service principal on Databricks, the job's run-as identity in a job,
the CLI profile (`DATABRICKS_CONFIG_PROFILE`) on a laptop. A service principal's OAuth token expires, so every
attempt takes the SDK config's headers afresh (`Config.authenticate()` caches and refreshes them); no Anthropic key
is read. The caller needs USE CATALOG on `system`, USE SCHEMA on `system.ai` and EXECUTE on the service.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import anthropic

from bookdesk.model.anthropic_model import AnthropicModel
from bookdesk.model.model_service import ModelError

if TYPE_CHECKING:
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.config import Config

DEFAULT_GATEWAY_MODEL = "system.ai.claude-sonnet-5-5"
GATEWAY_PATH = "/ai-gateway/anthropic"
# The SDK consults ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN in the environment unless a credential is passed
# explicitly (anthropic `Anthropic.__init__`); this one is a placeholder, never a secret, which `DatabricksAuth`
# replaces on every attempt before the request is built. (The SDK's own `credentials=` provider would add the
# `anthropic-beta: oauth-2025-04-20` flag, which the gateway refuses with a 400: the slice's probe.)
PLACEHOLDER_TOKEN = "set-per-request-by-the-databricks-sdk"


class DatabricksAuth(anthropic.Middleware):
    """Each attempt (a retry included) carries the Databricks SDK config's current authentication headers."""

    def __init__(self, config: Config) -> None:
        self._config = config

    def headers(self) -> dict[str, str]:
        try:
            headers = self._config.authenticate()
        except Exception as err:  # the SDK raises many types; a token never reaches the message
            raise ModelError(
                f"The Databricks credentials for Unity Gateway could not be read ({type(err).__name__})"
            ) from None
        if not headers.get("Authorization"):
            raise ModelError("The Databricks credentials for Unity Gateway gave no Authorization header")
        return headers

    def handle(self, request: anthropic.APIRequest, call_next: anthropic.CallNext) -> anthropic.APIResponse[Any]:
        return call_next(request.copy(headers={**request.headers, **self.headers()}))


def workspace_client() -> WorkspaceClient:
    """The SDK's default credentials: the app's or the job's principal on Databricks, the CLI profile locally."""
    from databricks.sdk import WorkspaceClient

    try:
        return WorkspaceClient()
    except Exception as err:  # no profile or no host; the type only, as the secret reads do
        raise ModelError(
            "MODEL_PROVIDER=databricks needs Databricks credentials: the app's or job's own on Databricks, "
            f"DATABRICKS_CONFIG_PROFILE on a laptop ({type(err).__name__})"
        ) from None


def gateway_client(config: Config, http_client: Any = None) -> anthropic.Anthropic:
    """The Anthropic client on the workspace's Unity Gateway; `http_client` is the tests' transport."""
    host = (config.host or "").rstrip("/")
    if not host:
        raise ModelError("MODEL_PROVIDER=databricks needs a workspace host in the Databricks config")
    return anthropic.Anthropic(
        base_url=f"{host}{GATEWAY_PATH}",
        auth_token=PLACEHOLDER_TOKEN,
        middleware=[DatabricksAuth(config)],
        max_retries=2,
        timeout=60.0,
        http_client=http_client,
    )


def gateway_model(
    workspace: WorkspaceClient | None = None, model: str = DEFAULT_GATEWAY_MODEL, http_client: Any = None
) -> AnthropicModel:
    """`AnthropicModel` over Unity Gateway, provider `databricks`."""
    config = (workspace or workspace_client()).config
    return AnthropicModel(client=gateway_client(config, http_client), model=model, provider="databricks")
