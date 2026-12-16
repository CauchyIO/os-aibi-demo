"""
Databricks-hosted Claude through Unity Gateway (CAU-2386), without network: `MODEL_PROVIDER=databricks` builds the
Anthropic client on `<host>/ai-gateway/anthropic` with the `system.ai` model service; every request, retries and
the tool turns' derived clients included, carries the fake Databricks SDK config's current token; and no
`ANTHROPIC_API_KEY` is looked at, in the mapping the selection reads or in the process environment the SDK reads.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, MutableMapping
from functools import partial
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import BaseModel

import bookdesk.model
from bookdesk.model import (
    DEFAULT_GATEWAY_MODEL,
    AnthropicModel,
    ModelError,
    ModelRequest,
    create_model_service,
    gateway,
)
from bookdesk.model.tool_use import ToolRequest, ToolSpec

pytestmark = pytest.mark.unit

HOST = "https://adb-123.4.azuredatabricks.net/"
GATEWAY = "https://adb-123.4.azuredatabricks.net/ai-gateway/anthropic/"


class FakeConfig:
    """The SDK config's `authenticate()`: a new token each time, as after a refresh."""

    def __init__(self, host: str = HOST) -> None:
        self.host = host
        self.calls = 0

    def authenticate(self) -> dict[str, str]:
        self.calls += 1
        return {"Authorization": f"Bearer dbx-token-{self.calls}"}


def fake_workspace(config: FakeConfig) -> Any:
    return SimpleNamespace(config=config)


class Recorder:
    """An `httpx2` transport that answers with queued replies and keeps every request it saw."""

    def __init__(self, *replies: tuple[int, dict[str, Any]]) -> None:
        self.replies = list(replies)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        status, body = self.replies.pop(0)
        return httpx2.Response(status, json=body)

    def client(self) -> anthropic.DefaultHttpxClient:
        return anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self))

    def auth(self) -> list[str | None]:
        return [r.headers.get("authorization") for r in self.requests]


class RecordingEnv(MutableMapping[str, str]):
    """`os.environ` that remembers every key read from it."""

    def __init__(self, inner: MutableMapping[str, str]) -> None:
        self.inner = inner
        self.read: set[str] = set()

    def __getitem__(self, key: str) -> str:
        self.read.add(key)
        return self.inner[key]

    def __setitem__(self, key: str, value: str) -> None:
        self.inner[key] = value

    def __delitem__(self, key: str) -> None:
        del self.inner[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.inner)

    def __len__(self) -> int:
        return len(self.inner)

    def __contains__(self, key: object) -> bool:
        if isinstance(key, str):
            self.read.add(key)
        return key in self.inner


def message(content: list[dict[str, Any]], stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": DEFAULT_GATEWAY_MODEL,
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 2},
    }


TEXT = message([{"type": "text", "text": "ok"}])
TOOL = message([{"type": "tool_use", "id": "toolu_1", "name": "run_sql", "input": {"sql": "SELECT 1"}}], "tool_use")
TOOL_REQUEST = ToolRequest(
    system="brief", messages=[{"role": "user", "content": "How is savings?"}], tools=[ToolSpec("run_sql", "SQL", {})]
)


class Answer(BaseModel):
    answer: str


def model_from_selection(
    monkeypatch: pytest.MonkeyPatch, config: FakeConfig, recorder: Recorder, env: dict[str, str]
) -> AnthropicModel:
    """`create_model_service` as the app calls it, with the gateway's workspace and transport faked."""
    monkeypatch.setattr(gateway, "workspace_client", lambda: fake_workspace(config))
    monkeypatch.setattr(bookdesk.model, "gateway_model", partial(gateway.gateway_model, http_client=recorder.client()))
    model = create_model_service(env)
    assert isinstance(model, AnthropicModel)
    return model


def test_databricks_builds_the_anthropic_client_on_the_gateway_with_the_system_ai_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, recorder = FakeConfig(), Recorder((200, TEXT))
    model = model_from_selection(monkeypatch, config, recorder, {"MODEL_PROVIDER": "databricks"})
    assert model.provider == "databricks" and model.model == "system.ai.claude-sonnet-5-5"
    assert str(model.client.base_url) == GATEWAY
    assert model.complete(ModelRequest(system="s", user="u")).text == "ok"
    sent = recorder.requests[0]
    assert str(sent.url) == f"{GATEWAY}v1/messages"
    assert json.loads(sent.content)["model"] == "system.ai.claude-sonnet-5-5"
    # the override names another model service; a host without its slash gives the same base URL
    config = FakeConfig(HOST.rstrip("/"))
    other = model_from_selection(
        monkeypatch, config, Recorder(), {"MODEL_PROVIDER": "databricks", "DATABRICKS_MODEL_SERVICE": "system.ai.x"}
    )
    assert other.model == "system.ai.x" and str(other.client.base_url) == GATEWAY


def test_each_request_carries_a_fresh_sdk_token_and_no_anthropic_key_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-must-not-be-read")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "must-not-be-read")
    environ = RecordingEnv(os.environ)
    monkeypatch.setattr(os, "environ", environ)
    selection_env = RecordingEnv({"MODEL_PROVIDER": "databricks", "ANTHROPIC_API_KEY": "sk-ant-must-not-be-read"})
    config = FakeConfig()
    recorder = Recorder((200, TEXT), (200, message([{"type": "text", "text": '{"answer": "yes"}'}])), (200, TOOL))
    monkeypatch.setattr(gateway, "workspace_client", lambda: fake_workspace(config))
    monkeypatch.setattr(bookdesk.model, "gateway_model", partial(gateway.gateway_model, http_client=recorder.client()))

    model = create_model_service(selection_env)
    assert isinstance(model, AnthropicModel)
    model.complete(ModelRequest(system="s", user="u"))
    assert model.complete_json(ModelRequest(system="s", user="u"), Answer).value == Answer(answer="yes")
    turn = model.converse(TOOL_REQUEST)  # a client derived with `with_options`, as every tool turn is
    assert turn.calls[0].name == "run_sql"

    assert recorder.auth() == ["Bearer dbx-token-1", "Bearer dbx-token-2", "Bearer dbx-token-3"]
    assert config.calls == 3
    for sent in recorder.requests:
        assert "x-api-key" not in sent.headers
        assert "oauth" not in sent.headers.get("anthropic-beta", "")  # the gateway refuses the OAuth beta flag
    assert model.client.api_key is None
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY_SECRET"} & selection_env.read
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"} & environ.read


def test_a_retry_takes_the_token_again(monkeypatch: pytest.MonkeyPatch) -> None:
    overloaded = {"type": "error", "error": {"type": "overloaded_error"}}
    config, recorder = FakeConfig(), Recorder((529, overloaded), (200, TEXT))
    monkeypatch.setattr(anthropic._base_client.BaseClient, "_calculate_retry_timeout", lambda *a, **k: 0.0)
    model = gateway.gateway_model(fake_workspace(config), http_client=recorder.client())
    model.complete(ModelRequest(system="s", user="u"))
    assert recorder.auth() == ["Bearer dbx-token-1", "Bearer dbx-token-2"]


def test_without_workspace_credentials_the_selection_says_so_and_names_no_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import databricks.sdk

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("default auth: cannot configure default credentials, token=dapi-must-not-leak")

    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", refuse)
    with pytest.raises(ModelError, match="DATABRICKS_CONFIG_PROFILE") as raised:
        create_model_service({"MODEL_PROVIDER": "databricks"})
    assert "dapi" not in str(raised.value)


def test_a_config_that_cannot_authenticate_fails_the_call_with_a_model_error_naming_no_value() -> None:
    class Refusing(FakeConfig):
        def authenticate(self) -> dict[str, str]:
            raise RuntimeError("expired dapi-must-not-leak")

    recorder = Recorder()
    model = gateway.gateway_model(fake_workspace(Refusing()), http_client=recorder.client())
    with pytest.raises(ModelError, match="could not be read \\(RuntimeError\\)") as raised:
        model.complete(ModelRequest(system="s", user="u"))
    assert "dapi" not in str(raised.value) and recorder.requests == []
    with pytest.raises(ModelError, match="workspace host"):
        gateway.gateway_model(fake_workspace(FakeConfig("")))
