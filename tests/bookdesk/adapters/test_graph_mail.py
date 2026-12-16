"""The Graph mail adapter with the token source mocked: no network, no token in any message."""

import base64
import io
import json
import urllib.error
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from databricks.sdk.errors import PermissionDenied
from databricks.sdk.service.catalog import AzureActiveDirectoryToken, TemporaryCredentials

from bookdesk.adapters.graph_mail import (
    GRAPH_SCOPE,
    INLINE_ATTACHMENT_LIMIT,
    REQUEST_LIMIT,
    CredentialError,
    Delivery,
    DeveloperTokenSource,
    GraphError,
    ServiceCredentialTokenSource,
    build_message,
    deliver,
    request_body,
    select_token_source,
    send_mail,
    write_mail,
)

pytestmark = pytest.mark.unit

FAKE_TOKEN = "fake-token-never-real"


class FakeTokenSource:
    def __init__(self) -> None:
        self.calls = 0

    def graph_token(self) -> str:
        self.calls += 1
        return FAKE_TOKEN


class FakeResponse:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeOpener:
    """Records the request; answers `status`, or raises `error`."""

    def __init__(self, status: int = 202, error: Exception | None = None) -> None:
        self.status = status
        self.error = error
        self.requests: list[Any] = []

    def __call__(self, request: Any, timeout: float | None = None) -> FakeResponse:
        self.requests.append(request)
        if self.error:
            raise self.error
        return FakeResponse(self.status)


def http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://graph.microsoft.com/x", code, "Forbidden", {}, io.BytesIO(body))  # type: ignore[arg-type]


def test_build_message_carries_html_body_recipients_and_sent_items() -> None:
    payload = build_message("Hello", "<p>Hi</p>", ["a@cauchy.io", " b@cauchy.io "])
    assert payload["saveToSentItems"] is True
    message = payload["message"]
    assert message["subject"] == "Hello"
    assert message["body"] == {"contentType": "HTML", "content": "<p>Hi</p>"}
    assert [r["emailAddress"]["address"] for r in message["toRecipients"]] == ["a@cauchy.io", "b@cauchy.io"]
    assert "attachments" not in message


def test_build_message_encodes_attachments_and_refuses_three_megabytes() -> None:
    payload = build_message("S", "<p/>", ["a@cauchy.io"], [("report.html", b"<html/>"), ("data.bin", b"\x00\x01")])
    items = payload["message"]["attachments"]
    assert [i["@odata.type"] for i in items] == ["#microsoft.graph.fileAttachment"] * 2
    assert items[0]["name"] == "report.html"
    assert items[0]["contentType"] == "text/html"
    assert base64.b64decode(items[0]["contentBytes"]) == b"<html/>"
    assert items[1]["contentType"] == "application/octet-stream"
    with pytest.raises(ValueError, match="under 3 MB"):
        build_message("S", "<p/>", ["a@cauchy.io"], [("big.html", b"x" * (INLINE_ATTACHMENT_LIMIT + 1))])


def test_build_message_refuses_no_recipient_and_no_subject() -> None:
    with pytest.raises(ValueError, match="to is empty"):
        build_message("S", "<p/>", [" "])
    with pytest.raises(ValueError, match="subject is empty"):
        build_message(" ", "<p/>", ["a@cauchy.io"])


def test_send_mail_posts_as_sender_with_the_bearer_and_returns_202() -> None:
    opener = FakeOpener(202)
    source = FakeTokenSource()
    status = send_mail("S", "<p/>", ["a@cauchy.io"], None, "noreply@cauchy.io", token_source=source, urlopen=opener)
    assert status == 202
    assert source.calls == 1
    [request] = opener.requests
    assert request.full_url == "https://graph.microsoft.com/v1.0/users/noreply@cauchy.io/sendMail"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == f"Bearer {FAKE_TOKEN}"
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data)["message"]["subject"] == "S"


def test_send_mail_raises_graph_error_without_the_token() -> None:
    body = json.dumps({"error": {"code": "ErrorAccessDenied", "message": "Access is denied."}}).encode()
    opener = FakeOpener(error=http_error(403, body))
    with pytest.raises(GraphError) as denied:
        send_mail("S", "<p/>", ["a@cauchy.io"], token_source=FakeTokenSource(), urlopen=opener)
    assert denied.value.status == 403
    assert "Access is denied." in str(denied.value)
    assert FAKE_TOKEN not in str(denied.value)
    with pytest.raises(GraphError, match="did not answer 202"):
        send_mail("S", "<p/>", ["a@cauchy.io"], token_source=FakeTokenSource(), urlopen=FakeOpener(200))


def test_select_token_source_by_environment() -> None:
    assert select_token_source({}) is None
    assert isinstance(select_token_source({"DATABRICKS_RUNTIME_VERSION": "client.6"}), ServiceCredentialTokenSource)
    assert isinstance(select_token_source({"MAIL_TOKEN_SOURCE": "azure"}), DeveloperTokenSource)
    assert isinstance(select_token_source({"MAIL_TOKEN_SOURCE": "service-credential"}), ServiceCredentialTokenSource)
    assert select_token_source({"MAIL_TOKEN_SOURCE": "none", "DATABRICKS_RUNTIME_VERSION": "client.6"}) is None
    with pytest.raises(ValueError, match="MAIL_TOKEN_SOURCE"):
        select_token_source({"MAIL_TOKEN_SOURCE": "smtp"})


class FakeCredential:
    def __init__(self) -> None:
        self.scopes: list[str] = []

    def get_token(self, scope: str) -> Any:
        self.scopes.append(scope)
        return type("Token", (), {"token": FAKE_TOKEN})()


def test_token_sources_ask_the_graph_default_scope() -> None:
    credential = FakeCredential()
    names: list[str] = []

    def provider(name: str) -> FakeCredential:
        names.append(name)
        return credential

    assert ServiceCredentialTokenSource(provider=provider).graph_token() == FAKE_TOKEN
    assert names == ["mailsender"]
    assert DeveloperTokenSource(credential=lambda: credential).graph_token() == FAKE_TOKEN
    assert credential.scopes == [GRAPH_SCOPE, GRAPH_SCOPE]


class FakeCredentialsApi:
    """The SDK's `credentials` service: records the call, answers with a temporary credential or raises."""

    def __init__(self, token: str | None = FAKE_TOKEN, error: Exception | None = None) -> None:
        self.token = token
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def generate_temporary_service_credential(self, **kwargs: Any) -> TemporaryCredentials:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        aad = AzureActiveDirectoryToken(aad_token=self.token) if self.token else None
        return TemporaryCredentials(azure_aad=aad)


def failing_provider(name: str) -> Any:
    raise AttributeError("dbutils.credentials has no getServiceCredentialsProvider here")


def test_the_service_credential_takes_dbutils_first_and_does_not_ask_the_sdk() -> None:
    api = FakeCredentialsApi()
    source = ServiceCredentialTokenSource(
        provider=lambda name: FakeCredential(), client=lambda: SimpleNamespace(credentials=api)
    )
    assert source.graph_token() == FAKE_TOKEN
    assert source.route == "dbutils" and api.calls == []


def test_the_service_credential_falls_back_to_the_sdk_route_arie_verified() -> None:
    api = FakeCredentialsApi()
    source = ServiceCredentialTokenSource(provider=failing_provider, client=lambda: SimpleNamespace(credentials=api))
    assert source.graph_token() == FAKE_TOKEN
    [call] = api.calls
    assert call["credential_name"] == "mailsender"
    assert call["azure_options"].resources == [GRAPH_SCOPE]
    assert source.route == "sdk, after dbutils AttributeError"
    sent = deliver("S", "<p/>", ["a@cauchy.io"], token_source=source, urlopen=FakeOpener(202))
    assert (
        sent.line()
        == "sent through ServiceCredentialTokenSource (sdk, after dbutils AttributeError), Graph answered 202"
    )


def test_the_service_credential_names_both_failures_and_never_a_message() -> None:
    denied = PermissionDenied("secret detail that must not be shown", error_code="PERMISSION_DENIED")
    source = ServiceCredentialTokenSource(
        provider=failing_provider, client=lambda: SimpleNamespace(credentials=FakeCredentialsApi(error=denied))
    )
    with pytest.raises(CredentialError) as refused:
        source.graph_token()
    assert str(refused.value) == (
        "service credential 'mailsender' gave no token: dbutils AttributeError, sdk PermissionDenied PERMISSION_DENIED"
    )
    assert "secret detail" not in str(refused.value) and "getServiceCredentialsProvider" not in str(refused.value)
    empty = ServiceCredentialTokenSource(
        provider=failing_provider, client=lambda: SimpleNamespace(credentials=FakeCredentialsApi(token=None))
    )
    with pytest.raises(CredentialError, match="sdk CredentialError"):
        empty.graph_token()


def test_the_whole_request_is_refused_at_four_megabytes_before_any_call(tmp_path: Path) -> None:
    # two attachments under the 3 MB inline limit each, together over Graph's 4 MB request
    attachments = [("a.bin", b"x" * (2 * 1024 * 1024)), ("b.bin", b"y" * (2 * 1024 * 1024))]
    opener = FakeOpener(202)
    source = FakeTokenSource()
    with pytest.raises(ValueError, match="under 4 MB"):
        send_mail("S", "<p/>", ["a@cauchy.io"], attachments, token_source=source, urlopen=opener)
    assert opener.requests == [] and source.calls == 0
    with pytest.raises(ValueError, match="under 4 MB"):
        write_mail("S", "<p/>", ["a@cauchy.io"], attachments, out_dir=tmp_path)
    assert list(tmp_path.iterdir()) == []
    small = request_body(build_message("S", "<p/>", ["a@cauchy.io"], [("a.bin", b"x" * 1024)]))
    assert len(small) < REQUEST_LIMIT and json.loads(small)["message"]["subject"] == "S"


def test_write_mail_renders_the_mail_and_its_envelope(tmp_path: Path) -> None:
    now = datetime(2026, 10, 19, 20, 0, tzinfo=UTC)
    path = write_mail(
        "Book Desk: smoke", "<p>Hi</p>", ["a@cauchy.io"], [("x/r.html", b"<i/>")], out_dir=tmp_path / "mail", now=now
    )
    assert path == tmp_path / "mail" / "20261019T200000Z-book-desk-smoke.html"
    assert path.read_text() == "<p>Hi</p>"
    envelope = json.loads((tmp_path / "mail" / "20261019T200000Z-book-desk-smoke.json").read_text())
    assert envelope == {
        "sent": False,
        "from": "noreply@cauchy.io",
        "to": ["a@cauchy.io"],
        "subject": "Book Desk: smoke",
        "attachments": ["x/r.html"],
    }
    assert (tmp_path / "mail" / "20261019T200000Z-book-desk-smoke-r.html").read_bytes() == b"<i/>"
    with pytest.raises(ValueError, match="to is empty"):
        write_mail("S", "<p/>", [], out_dir=tmp_path / "mail")


def test_deliver_writes_without_a_source_and_sends_with_one(tmp_path: Path) -> None:
    written = deliver("S", "<p/>", ["a@cauchy.io"], environ={}, out_dir=tmp_path)
    assert written.sent is False and written.path is not None and written.path.parent == tmp_path
    assert written.line().startswith("not sent (token source none), written to ")
    opener = FakeOpener(202)
    sent = deliver("S", "<p/>", ["a@cauchy.io"], token_source=FakeTokenSource(), urlopen=opener)
    assert sent == Delivery(sent=True, source="FakeTokenSource", status=202)
    assert sent.line() == "sent through FakeTokenSource, Graph answered 202"
    assert len(opener.requests) == 1
