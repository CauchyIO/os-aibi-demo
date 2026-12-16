"""
Which model the process talks to. MODEL_PROVIDER=anthropic|databricks|none decides: `databricks` is
Databricks-hosted Claude through Unity Gateway as the process's Databricks identity (`gateway.py`, the
service `DATABRICKS_MODEL_SERVICE`, `system.ai.claude-sonnet-5-5` by default; the apps on acc, CAU-2386),
`anthropic` the Anthropic API with a key. When it is unset, an ANTHROPIC_API_KEY in the environment (or
.env) means anthropic, as does ANTHROPIC_API_KEY_SECRET naming a Unity Catalog secret, otherwise none.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping

from bookdesk.model.anthropic_model import DEFAULT_ANTHROPIC_MODEL, AnthropicModel
from bookdesk.model.gateway import DEFAULT_GATEWAY_MODEL, gateway_model
from bookdesk.model.model_service import (
    ModelError,
    ModelRequest,
    ModelResponse,
    ModelService,
    NoModel,
    StructuredResponse,
    parse_json_object,
)
from bookdesk.model.secrets import read_uc_secret

__all__ = [
    "DEFAULT_ANTHROPIC_MODEL",
    "DEFAULT_GATEWAY_MODEL",
    "AnthropicModel",
    "ModelError",
    "ModelRequest",
    "ModelResponse",
    "ModelService",
    "NoModel",
    "StructuredResponse",
    "create_model_service",
    "gateway_model",
    "parse_json_object",
]

log = logging.getLogger(__name__)


def create_model_service(env: Mapping[str, str] | None = None) -> ModelService:
    e = os.environ if env is None else env
    provider = e.get("MODEL_PROVIDER")
    if provider == "databricks":
        # no key is looked at: the Databricks SDK's credentials, refreshed per request (gateway.py)
        return gateway_model(model=e.get("DATABRICKS_MODEL_SERVICE") or DEFAULT_GATEWAY_MODEL)
    if provider == "none":
        return NoModel()
    key = e.get("ANTHROPIC_API_KEY")
    secret = e.get("ANTHROPIC_API_KEY_SECRET")
    if (provider or ("anthropic" if key or secret else "none")) != "anthropic":
        return NoModel()
    if not key and secret:
        try:
            key = read_uc_secret(secret)
        except ModelError as err:
            # fallback by design: the app runs on rules and the curated list, and says so
            log.warning("%s; running without a model", err)
            return NoModel()
    if not key:
        raise ModelError("MODEL_PROVIDER=anthropic needs ANTHROPIC_API_KEY or ANTHROPIC_API_KEY_SECRET")
    return AnthropicModel(key, e.get("ANTHROPIC_MODEL") or DEFAULT_ANTHROPIC_MODEL)
