"""The identity the app sees: the forwarded headers, the on-behalf-of token, and what health and whoami report."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bookdesk.app import create_app, create_context
from bookdesk.identity import LOCAL_DEVELOPER, NOBODY, SERVICE_PRINCIPAL, current_identity, read_identity

pytestmark = pytest.mark.unit


def test_read_identity_from_the_platform_headers() -> None:
    identity, token = read_identity(
        {
            "x-forwarded-email": "ana@bank.example",
            "x-forwarded-preferred-username": "ana",
            "x-forwarded-user": "1234",
            "x-forwarded-access-token": "tok-1",
        }
    )
    assert identity.email == "ana@bank.example" and identity.user == "ana" and identity.on_behalf_of
    assert identity.execution_identity == "on behalf of ana@bank.example"
    assert token == "tok-1"
    assert identity.to_wire().model_dump(by_alias=True) == {
        "email": "ana@bank.example",
        "user": "ana",
        "onBehalfOf": True,
    }


def test_identity_without_a_token_is_the_service_principal_and_without_headers_nobody() -> None:
    headers_only, token = read_identity({"x-forwarded-email": "ana@bank.example", "x-forwarded-user": "1234"})
    assert token is None and not headers_only.on_behalf_of and headers_only.user == "1234"
    assert headers_only.execution_identity == SERVICE_PRINCIPAL
    nobody, token = read_identity({})
    assert nobody == NOBODY and token is None
    assert nobody.execution_identity == LOCAL_DEVELOPER
    assert current_identity() == NOBODY  # outside a request


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    ctx = create_context(
        data_dir=tmp_path / "nodata", state_db=tmp_path / "state.duckdb", reports_dir=tmp_path / "reports"
    )
    return TestClient(create_app(ctx, scheduler=False))


def test_health_reports_the_identity_the_app_sees(client: TestClient) -> None:
    local = client.get("/api/health").json()
    assert local["identity"] == {"email": None, "user": None, "onBehalfOf": False}
    obo = client.get(
        "/api/health",
        headers={"x-forwarded-email": "ana@bank.example", "x-forwarded-access-token": "tok-1"},
    ).json()
    assert obo["identity"] == {"email": "ana@bank.example", "user": None, "onBehalfOf": True}
    assert "tok-1" not in obo.__repr__()
    # the context variable does not leak past the request
    assert client.get("/api/health").json()["identity"]["onBehalfOf"] is False


def test_whoami_names_who_the_queries_run_as(client: TestClient) -> None:
    obo = client.get(
        "/api/whoami",
        headers={"x-forwarded-email": "ana@bank.example", "x-forwarded-user": "ana", "x-forwarded-access-token": "t"},
    ).json()
    assert obo == {
        "user": "ana",
        "email": "ana@bank.example",
        "executionIdentity": "on behalf of ana@bank.example",
        "source": "databricks",
    }
    sp = client.get("/api/whoami", headers={"x-forwarded-email": "ana@bank.example"}).json()
    assert sp["executionIdentity"] == SERVICE_PRINCIPAL and sp["user"] == "ana@bank.example"
    local = client.get("/api/whoami").json()
    assert local["source"] == "local" and local["executionIdentity"] == LOCAL_DEVELOPER
