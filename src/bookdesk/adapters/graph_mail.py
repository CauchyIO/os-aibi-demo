"""Microsoft Graph: one mail, sent as the estate identity through the `mailsender` service credential.

The one Graph integration of the package (CAU-2154). `send_mail` posts `users/{sender}/sendMail`
with an HTML body, the recipients and inline `fileAttachment`s under 3 MB (a larger file needs a
draft message and an upload session, which this module does not implement; it is refused with a
clear error), the whole request under Graph's 4 MB (CAU-2211, from PR #2's handoff), with
`saveToSentItems` so the sender's Sent Items is the audit trail; Graph answers 202 Accepted
(https://learn.microsoft.com/en-us/graph/api/user-sendmail).

The bearer token comes from a `TokenSource`, chosen by `select_token_source`:

- in a job, `ServiceCredentialTokenSource`: `dbutils.credentials.getServiceCredentialsProvider("mailsender")`
  hands an Azure credential for the foundation's mail access connector and `get_token` on the Graph
  `.default` scope is the token; Exchange Online scopes that identity to the sender mailbox
  `noreply@cauchy.io`. No app registration, no client secret, nothing in a Unity Catalog secret
  (https://learn.microsoft.com/en-us/azure/databricks/connect/unity-catalog/cloud-services/use-service-credentials).
  When that route fails (environment 6 turns the Py4J gateway off), the same credential is asked
  through the SDK, `credentials.generate_temporary_service_credential` with the `.default` scope as
  its Azure resource: the route of Arie's verified East US send (PR #2, CAU-2149; CAU-2211);
- on a laptop, `DeveloperTokenSource`: `azure-identity`'s `DefaultAzureCredential` after `az login`,
  only when `MAIL_TOKEN_SOURCE=azure` is set, since the developer's identity has that access only
  when it is granted on the connector;
- otherwise `deliver` sends nothing and writes the rendered mail under `data/out/mail/`, so a local
  run of any workflow shows what it would have sent (Databricks over local: the acc job is the
  reference).

One request needs no HTTP library: Python's own `urllib.request` makes it. The token is sent in
the `Authorization` header only; no function returns it to a caller, and no message of this
module, logged or raised, holds it or a header.

`build_message` and `send_mail` are taken from Arie's draft PR #2 (`jobs/send-report/send_report.py`,
CAU-2149), generalised from one attachment to a list; the operating checklist of its README is
`docs/RUNBOOK.md` § Email.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from bookdesk.config import DATA_OUT_DIR

SENDER = "noreply@cauchy.io"
SERVICE_CREDENTIAL = "mailsender"
GRAPH_SCOPE = "https://graph.microsoft.com/.default"
GRAPH_SEND_MAIL = "https://graph.microsoft.com/v1.0/users/{sender}/sendMail"
# sendMail takes inline attachments only under 3 MB (https://learn.microsoft.com/en-us/graph/outlook-large-attachments)
INLINE_ATTACHMENT_LIMIT = 3 * 1024 * 1024
# and a whole request, base64 attachments included, under 4 MB (PR #2's handoff, CAU-2211)
REQUEST_LIMIT = 4 * 1024 * 1024
TIMEOUT_SECONDS = 30
# Where a run without a token source writes the mail it did not send.
MAIL_OUT_DIR = DATA_OUT_DIR / "mail"
# `service-credential`, `azure` or `none`; unset means the service credential in a job, nothing elsewhere.
TOKEN_SOURCE_ENV = "MAIL_TOKEN_SOURCE"
# Set by the Databricks runtime, serverless included; absent on a laptop.
JOB_ENV = "DATABRICKS_RUNTIME_VERSION"

Attachment = tuple[str, bytes]
Opener = Callable[..., Any]


class GraphError(RuntimeError):
    """Graph refused the call: its HTTP status and its error message, never a header."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"Graph answered {status}: {message}")
        self.status = status


class TokenSource(Protocol):
    """Where the bearer token for the Graph `.default` scope comes from."""

    def graph_token(self) -> str: ...


class CredentialError(RuntimeError):
    """The service credential gave no token by either route: the error types and codes only, never a token."""


def _described(error: Exception) -> str:
    """An error as its type and, for a Databricks API error, its code; never its message, which no one vetted."""
    code = getattr(error, "error_code", None)
    return f"{type(error).__name__} {code}" if isinstance(code, str) and code else type(error).__name__


class ServiceCredentialTokenSource:
    """In a job: the Unity Catalog service credential, through `dbutils.credentials`, else through the SDK.

    `route` says which route gave the last token: `dbutils`, or `sdk` with the reason `dbutils` failed.
    """

    def __init__(
        self,
        credential_name: str = SERVICE_CREDENTIAL,
        *,
        provider: Callable[[str], Any] | None = None,
        client: Callable[[], Any] | None = None,
    ) -> None:
        self.credential_name = credential_name
        self._provider = provider
        self._client = client
        self.route = ""

    def graph_token(self) -> str:
        try:
            token = str(self._credential().get_token(GRAPH_SCOPE).token)
        except Exception as first:  # any failure of the first route: the second is the verified one
            try:
                token = self._sdk_token()
            except Exception as second:
                raise CredentialError(
                    f"service credential {self.credential_name!r} gave no token: "
                    f"dbutils {_described(first)}, sdk {_described(second)}"
                ) from None
            self.route = f"sdk, after dbutils {_described(first)}"
            return token
        self.route = "dbutils"
        return token

    def _credential(self) -> Any:
        if self._provider is not None:
            return self._provider(self.credential_name)
        from databricks.sdk.runtime import dbutils

        # the SDK's stub types this proxy without the name argument the docs pass; the call is the documented one
        credentials: Any = dbutils.credentials
        return credentials.getServiceCredentialsProvider(self.credential_name)

    def _sdk_token(self) -> str:
        """`generate_temporary_service_credential` as the job's run-as identity, the Graph scope as the resource."""
        from databricks.sdk.service.catalog import GenerateTemporaryServiceCredentialAzureOptions

        if self._client is not None:
            client = self._client()
        else:
            from databricks.sdk import WorkspaceClient

            client = WorkspaceClient()
        credential = client.credentials.generate_temporary_service_credential(
            credential_name=self.credential_name,
            azure_options=GenerateTemporaryServiceCredentialAzureOptions(resources=[GRAPH_SCOPE]),
        )
        token = credential.azure_aad.aad_token if credential.azure_aad else None
        if not token:
            raise CredentialError("the temporary service credential holds no Azure token")
        return str(token)


class DeveloperTokenSource:
    """On a laptop: `DefaultAzureCredential` (`az login`), when the developer's identity is granted on the connector."""

    def __init__(self, *, credential: Callable[[], Any] | None = None) -> None:
        self._credential = credential

    def graph_token(self) -> str:
        if self._credential is not None:
            return str(self._credential().get_token(GRAPH_SCOPE).token)
        from azure.identity import DefaultAzureCredential

        return str(DefaultAzureCredential().get_token(GRAPH_SCOPE).token)


def select_token_source(environ: Mapping[str, str] | None = None) -> TokenSource | None:
    """The token source for this process, or None when the mail is to be written, not sent."""
    env = os.environ if environ is None else environ
    choice = env.get(TOKEN_SOURCE_ENV, "").strip().lower()
    if choice == "service-credential" or (not choice and env.get(JOB_ENV)):
        return ServiceCredentialTokenSource()
    if choice == "azure":
        return DeveloperTokenSource()
    if choice in ("", "none"):
        return None
    raise ValueError(f"{TOKEN_SOURCE_ENV} is {choice!r}; use service-credential, azure or none")


def build_message(
    subject: str, html_body: str, to: Sequence[str], attachments: Sequence[Attachment] | None = None
) -> dict[str, Any]:
    """The sendMail body: HTML content, the recipients, inline file attachments, saved to Sent Items."""
    recipients = [address.strip() for address in to if address.strip()]
    if not recipients:
        raise ValueError("to is empty; pass at least one recipient")
    if not subject.strip():
        raise ValueError("subject is empty")
    message: dict[str, Any] = {
        "subject": subject,
        "body": {"contentType": "HTML", "content": html_body},
        "toRecipients": [{"emailAddress": {"address": address}} for address in recipients],
    }
    if attachments:
        items = []
        for name, content in attachments:
            if len(content) > INLINE_ATTACHMENT_LIMIT:
                raise ValueError(f"{name} is {len(content)} bytes; sendMail takes inline attachments under 3 MB")
            items.append(
                {
                    "@odata.type": "#microsoft.graph.fileAttachment",
                    "name": name,
                    "contentType": mimetypes.guess_type(name)[0] or "application/octet-stream",
                    "contentBytes": base64.b64encode(content).decode("ascii"),
                }
            )
        message["attachments"] = items
    return {"message": message, "saveToSentItems": True}


def request_body(payload: Mapping[str, Any]) -> bytes:
    """The sendMail request as Graph receives it, refused at 4 MB and over, before any call."""
    data = json.dumps(payload).encode("utf-8")
    if len(data) >= REQUEST_LIMIT:
        raise ValueError(f"the request is {len(data)} bytes; sendMail takes a request under 4 MB")
    return data


def send_mail(
    subject: str,
    html_body: str,
    to: Sequence[str],
    attachments: Sequence[Attachment] | None = None,
    sender: str = SENDER,
    *,
    token_source: TokenSource,
    urlopen: Opener = urllib.request.urlopen,
) -> int:
    """POST the mail as `sender`; return Graph's status, 202, or raise `GraphError`."""
    data = request_body(build_message(subject, html_body, to, attachments))
    request = urllib.request.Request(
        GRAPH_SEND_MAIL.format(sender=sender),
        data=data,
        headers={"Authorization": f"Bearer {token_source.graph_token()}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            status = int(response.status)
    except urllib.error.HTTPError as error:
        raise GraphError(error.code, _error_message(error)) from None
    if status != 202:
        raise GraphError(status, "sendMail did not answer 202 Accepted")
    return status


def _error_message(error: urllib.error.HTTPError) -> str:
    """Graph's `error.message` from the body when there is one, else the HTTP reason."""
    try:
        body = json.loads(error.read().decode("utf-8"))
        message = body.get("error", {}).get("message")
    except (ValueError, AttributeError, OSError):
        message = None
    return str(message or error.reason)


def write_mail(
    subject: str,
    html_body: str,
    to: Sequence[str],
    attachments: Sequence[Attachment] | None = None,
    sender: str = SENDER,
    *,
    out_dir: Path = MAIL_OUT_DIR,
    now: datetime | None = None,
) -> Path:
    """The no-send fallback: the body as `<stamp>-<subject>.html`, the envelope beside it as `.json`,
    the attachments as files; the message is built first so the fallback refuses what Graph would."""
    payload = build_message(subject, html_body, to, attachments)
    request_body(payload)
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    stem = f"{stamp}-{_slug(subject)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{stem}.html"
    path.write_text(html_body, encoding="utf-8")
    names = [item["name"] for item in payload["message"].get("attachments", [])]
    for name, content in attachments or ():
        (out_dir / f"{stem}-{Path(name).name}").write_bytes(content)
    envelope = {"sent": False, "from": sender, "to": list(to), "subject": subject, "attachments": names}
    (out_dir / f"{stem}.json").write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    return path


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "mail"


@dataclass(frozen=True)
class Delivery:
    """What `deliver` did: sent with Graph's status, or written to `path`; `source` names the token source."""

    sent: bool
    source: str
    status: int | None = None
    path: Path | None = None

    def line(self) -> str:
        if self.sent:
            return f"sent through {self.source}, Graph answered {self.status}"
        return f"not sent (token source {self.source}), written to {self.path}"


def deliver(
    subject: str,
    html_body: str,
    to: Sequence[str],
    attachments: Sequence[Attachment] | None = None,
    sender: str = SENDER,
    *,
    token_source: TokenSource | None = None,
    environ: Mapping[str, str] | None = None,
    out_dir: Path = MAIL_OUT_DIR,
    urlopen: Opener = urllib.request.urlopen,
) -> Delivery:
    """What every workflow calls: send through the process's token source, or write the mail when there is none."""
    source = token_source or select_token_source(environ)
    if source is None:
        path = write_mail(subject, html_body, to, attachments, sender, out_dir=out_dir)
        return Delivery(sent=False, source="none", path=path)
    status = send_mail(subject, html_body, to, attachments, sender, token_source=source, urlopen=urlopen)
    route = getattr(source, "route", "")
    name = f"{type(source).__name__} ({route})" if route else type(source).__name__
    return Delivery(sent=True, source=name, status=status)
