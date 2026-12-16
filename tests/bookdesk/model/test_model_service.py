from typing import Any

import pytest
from pydantic import BaseModel

import bookdesk.model
from bookdesk.model import ModelError, ModelRequest, NoModel, create_model_service, parse_json_object
from bookdesk.model.secrets import read_uc_secret

pytestmark = pytest.mark.unit


def test_parse_json_object_reads_a_fenced_or_bare_object() -> None:
    assert parse_json_object('```json\n{"a": 1}\n```')["a"] == 1
    assert parse_json_object('Here you go: {"a": 2}')["a"] == 2
    assert parse_json_object('{"a": "x}y", "b": {"c": 3}} {"d": 4}') == {"a": "x}y", "b": {"c": 3}}
    with pytest.raises(ModelError):
        parse_json_object("no object here")


def test_no_model_without_a_key_and_anthropic_with_one() -> None:
    assert create_model_service({}).provider == "none"
    m = create_model_service({"ANTHROPIC_API_KEY": "sk-test", "ANTHROPIC_MODEL": "claude-sonnet-5-5"})
    assert m.provider == "anthropic"
    assert m.model == "claude-sonnet-5-5"
    assert create_model_service({"ANTHROPIC_API_KEY": "sk-test"}).model == "claude-sonnet-5-5"
    assert create_model_service({"MODEL_PROVIDER": "none", "ANTHROPIC_API_KEY": "sk-test"}).provider == "none"
    with pytest.raises(ModelError):
        create_model_service({"MODEL_PROVIDER": "anthropic"})


class _FakeApiClient:
    def __init__(self, body: Any = None, error: Exception | None = None) -> None:
        self.body = body
        self.error = error
        self.calls: list[tuple[str, str, dict[str, str]]] = []

    def do(self, method: str, path: str, query: dict[str, str] | None = None) -> Any:
        self.calls.append((method, path, query or {}))
        if self.error:
            raise self.error
        return self.body


class _FakeWorkspace:
    def __init__(self, api_client: _FakeApiClient) -> None:
        self.api_client = api_client


def test_read_uc_secret_reads_the_value_through_the_rest_api_and_never_names_it() -> None:
    api = _FakeApiClient(body={"full_name": "book_desk_cauchy.secrets.anthropic_api_key", "effective_value": "sk-fake"})
    assert read_uc_secret("book_desk_cauchy.secrets.anthropic_api_key", client=_FakeWorkspace(api)) == "sk-fake"  # type: ignore[arg-type]
    assert api.calls == [
        ("GET", "/api/2.1/unity-catalog/secrets/book_desk_cauchy.secrets.anthropic_api_key", {"include_value": "true"})
    ]
    with pytest.raises(ModelError, match="returned no value"):
        read_uc_secret("c.s.k", client=_FakeWorkspace(_FakeApiClient(body={"full_name": "c.s.k"})))  # type: ignore[arg-type]
    with pytest.raises(ModelError) as err:
        read_uc_secret("c.s.k", client=_FakeWorkspace(_FakeApiClient(error=PermissionError("sk-leak"))))  # type: ignore[arg-type]
    assert "sk-leak" not in str(err.value) and "PermissionError" in str(err.value)
    with pytest.raises(ModelError, match="three parts"):
        read_uc_secret("not-a-secret")


def test_a_secret_that_cannot_be_read_falls_back_to_no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    # fallback by design: the app starts without a model and says so; the read is injected, no workspace is touched
    def refuse(name: str) -> str:
        raise ModelError(f"Unity Catalog secret {name} could not be read (Fake)")

    monkeypatch.setattr(bookdesk.model, "read_uc_secret", refuse)
    m = create_model_service({"ANTHROPIC_API_KEY_SECRET": "book_desk_cauchy.secrets.anthropic_api_key"})
    assert m.provider == "none"
    monkeypatch.setattr(bookdesk.model, "read_uc_secret", lambda name: "sk-from-secret")
    assert (
        create_model_service({"ANTHROPIC_API_KEY_SECRET": "book_desk_cauchy.secrets.anthropic_api_key"}).provider
        == "anthropic"
    )


def test_no_model_refuses_every_call() -> None:
    class Reply(BaseModel):
        a: int

    with pytest.raises(ModelError):
        NoModel().complete(ModelRequest(system="s", user="u"))
    with pytest.raises(ModelError):
        NoModel().complete_json(ModelRequest(system="s", user="u"), Reply)
