"""
Genie One through Unity Gateway's managed MCP server (CAU-2218; Victor, 2026-10-20, route A):
`https://<workspace>/ai-gateway/mcp-services/system.ai.genie_one_mcp`, called as the signed-in user with
their forwarded token as the Bearer (the apps' `ai-gateway` user scope). One question is one turn:

1. `genie_ask` with the question (the bank's preamble first, bookdesk/genie/settings.py) and, when the app
   has one, the warehouse in `_meta.warehouse_id`, so Genie One runs on the bank's serverless warehouse;
2. `genie_poll_response`, one call at a time, the next only after the last returned, waiting 1, 2, 3, then
   5 s between polls (the tool's own description asks for 2 to 5 s; read live on acc, 2026-10-20);
3. `genie_get_query_result` for each query the turn ran, at most five.

A turn may answer from a query Genie One does not return (a Genie space's, read live on acc, 2026-10-21, CAU-2219): the
final answer embeds its result (`#embed-query_…`) while the poll's text marks only the returned queries' results
(`begin:query_…`), and that query has no SQL and no item id to fetch (the tool's own description: "never use a
`query_*` embed id as `item_id`"). The tables the final answer prints are then the rows of the answer: they are read as
`answer_tables`, the shown rows and the number guard's evidence, and the reason says the SQL is missing.

Everything has to end inside `DEADLINE_S` (300 s; the turn runs in the background, bookdesk/genie/compare.py,
since the Apps proxy cuts a request at 120 s); a turn still running then is cancelled (best effort) and the
answer says it timed out. A JSON-RPC -32042 (the server
asks the user to sign in, URL elicitation) and every other failure become the answer's stated reason; the
other answer is never touched. The token goes into the Authorization header and nowhere else.
"""

from __future__ import annotations

import contextvars
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Protocol

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from mcp.types import URL_ELICITATION_REQUIRED, CallToolResult, TextContent

from bookdesk.api_types import AnswerStatus, Row

log = logging.getLogger(__name__)

MCP_PATH = "/ai-gateway/mcp-services/system.ai.genie_one_mcp"
# seconds to wait before each poll; the last one repeats
POLL_INTERVALS: tuple[float, ...] = (1.0, 2.0, 3.0, 5.0)
# the whole turn; it runs in the background, so no request waits for it (Victor, 2026-10-21: 300 s by default,
# `GENIE_ONE_DEADLINE_S` to change it)
DEADLINE_S = 300.0
CANCEL_S = 3.0  # kept back from the deadline for genie_cancel_response
# one MCP call: 30 s failed a live turn on acc with ReadTimeout while the turn took 52 s (CAU-2249, 2026-10-22); the
# turn's DEADLINE_S still bounds and cancels it
CALL_TIMEOUT_S = 120.0
MAX_QUERY_ITEMS = 5

NO_TOKEN = (
    "Genie One answers as the signed-in user, and this request carried no user token (it does on Databricks Apps)."
)
LOGIN = (
    "Genie One asks you to sign in again before it answers (MCP error -32042): "
    "open the app again and approve its access."
)
TIMEOUT = "Genie One gave no answer within {seconds:g} s; the question was cancelled."
WITHDRAWN = "The question was withdrawn from Genie One, because the Book Desk's own answer failed."


def workspace_host(env: Mapping[str, str]) -> str:
    """The workspace the app runs in: `DATABRICKS_HOST` (Databricks Apps set it), else the SDK's configuration."""
    host = env.get("DATABRICKS_HOST")
    if host:
        return host
    from databricks.sdk.core import Config

    configured = Config().host
    if not configured:
        raise GenieOneToolError("No workspace host: set DATABRICKS_HOST or a Databricks profile")
    return configured


def genie_one_url(host: str) -> str:
    """The Genie One MCP endpoint of a workspace, from its host with or without the scheme."""
    base = host.strip().rstrip("/")
    if not base.startswith(("https://", "http://")):
        base = f"https://{base}"
    return f"{base}{MCP_PATH}"


@dataclass
class GenieOneReply:
    status: AnswerStatus
    reason: str | None = None
    summary: str = ""
    # every query the turn ran, in order, and its rows; the answer shows the last one
    sqls: list[str] = field(default_factory=list)
    row_sets: list[list[Row]] = field(default_factory=list)
    # the tables the final answer prints (CAU-2219): the answer's rows when its query is not among `sqls`
    answer_tables: list[list[Row]] = field(default_factory=list)
    # the results the final answer embeds that the turn did not return (their SQL is unknown)
    not_returned: list[str] = field(default_factory=list)
    # replayed from a live recording on the laptop (bookdesk/genie/replay.py): `seconds` is the recorded time
    recorded: bool = False
    seconds: float = 0.0
    deep_link: str | None = None
    conversation_id: str | None = None
    response_id: str | None = None

    @property
    def sql(self) -> str:
        return self.sqls[-1] if self.sqls else ""

    @property
    def rows(self) -> list[Row]:
        """The rows the answer shows: the last query's, or the last table of the final answer when the query behind
        it was not returned (or none was)."""
        if self.answer_tables and (self.not_returned or not self.row_sets):
            return self.answer_tables[-1]
        return self.row_sets[-1] if self.row_sets else []

    @property
    def evidence(self) -> list[list[Row]]:
        """Every row set the answer's figures may come from: each query's and each table of the final answer."""
        return [*self.row_sets, *self.answer_tables]


_TABLE_LINE = re.compile(r"^\s*\|(.*)\|\s*$")
_TABLE_RULE = re.compile(r"^\s*\|?(\s*:?-{3,}:?\s*\|)+\s*(:?-{3,}:?\s*)?$")
# a query result the final answer embeds (`#embed-query_ab12cd`), and one the poll's text holds (`begin:query_ab12cd`)
_EMBEDDED_RESULT = re.compile(r"#embed-(query_\w+)")
_RETURNED_RESULT = re.compile(r"begin:(query_\w+)")


def results_not_returned(final_answer: str, poll_text: str) -> list[str]:
    """The query results the final answer embeds that are not among the results the poll returned."""
    returned = set(_RETURNED_RESULT.findall(poll_text))
    return [r for r in dict.fromkeys(_EMBEDDED_RESULT.findall(final_answer)) if r not in returned]


def _cells(line: str) -> list[str]:
    match = _TABLE_LINE.match(line)
    return [c.strip() for c in match.group(1).split("|")] if match else []


def _cell(text: str) -> object:
    """A table cell as a figure when it is one (`401`, `8087805.0`, `6.74812455E8`), else its text."""
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text) if re.fullmatch(r"[-+]?\d[\d.]*(?:[eE][-+]?\d+)?", text) else text
    except ValueError:
        return text


def answer_tables(text: str) -> list[list[Row]]:
    """The markdown tables of a final answer, each as rows keyed by its header."""
    lines = text.splitlines()
    tables: list[list[Row]] = []
    i = 0
    while i < len(lines) - 1:
        if _TABLE_LINE.match(lines[i]) and _TABLE_RULE.match(lines[i + 1]):
            header = _cells(lines[i])
            rows: list[Row] = []
            i += 2
            while i < len(lines) and _TABLE_LINE.match(lines[i]):
                rows.append({name: _cell(value) for name, value in zip(header, _cells(lines[i]), strict=False)})
                i += 1
            if rows:
                tables.append(rows)
        else:
            i += 1
    return tables


def cited_but_not_returned(reply: GenieOneReply) -> str | None:
    """What the reader must know when the final answer rests on a query result Genie One did not return."""
    if not reply.not_returned:
        return None
    if reply.answer_tables:
        checked = " The SQL shown is a check query it ran itself." if reply.sqls else ""
        return f"Genie showed a table but not the query behind it: the rows are that table.{checked}"
    return "Genie answered from a query it did not return, and showed no table of it."


class GenieOneAsker(Protocol):
    """What the comparison asks Genie One through: the live client, or its replay on the laptop (CAU-2219)."""

    def ask(self, question: str, token: str | None, withdrawn: threading.Event | None = None) -> GenieOneReply: ...


class GenieOneToolError(Exception):
    """A tool call that came back with `isError`, or without the structured result its schema promises."""


HttpClientFactory = Callable[[dict[str, str]], AbstractAsyncContextManager[httpx.AsyncClient]]


def _default_http_client(headers: dict[str, str]) -> httpx.AsyncClient:
    return httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(CALL_TIMEOUT_S), follow_redirects=False)


def _typed(value: object, type_text: str) -> object:
    """A cell as the SQL Statement Execution API types it: the rows arrive as strings."""
    if not isinstance(value, str):
        return value
    t = type_text.upper()
    try:
        if t.startswith(("INT", "BIGINT", "SMALLINT", "TINYINT", "LONG", "SHORT", "BYTE")):
            return int(value)
        if t.startswith(("DOUBLE", "FLOAT", "DECIMAL", "NUMERIC", "REAL")):
            return float(value)
    except ValueError:
        return value
    return value


def rows_of(result: dict[str, Any]) -> list[Row]:
    """`genie_get_query_result`'s columns and row lists as the app's rows."""
    columns = [c for c in result.get("columns") or [] if isinstance(c, dict)]
    names = [str(c.get("name") or f"col_{i}") for i, c in enumerate(columns)]
    types = [str(c.get("type_text") or "") for c in columns]
    return [
        {name: _typed(value, t) for name, t, value in zip(names, types, record, strict=False)}
        for record in result.get("rows") or []
        if isinstance(record, list)
    ]


def _leaves(err: BaseException) -> list[BaseException]:
    if isinstance(err, BaseExceptionGroup):
        return [leaf for inner in err.exceptions for leaf in _leaves(inner)]
    return [err]


def failure(err: BaseException, token: str | None, deadline_s: float) -> GenieOneReply:
    """The stated reason for a turn that raised; the token never reaches it."""

    def clean(text: str) -> str:
        # a real token is hundreds of characters; a short one would only mangle the text
        return (text.replace(token, "<token>") if token and len(token) >= 16 else text)[:300]

    leaves = _leaves(err)
    for leaf in leaves:
        if isinstance(leaf, McpError) and leaf.error.code == URL_ELICITATION_REQUIRED:
            return GenieOneReply(status="login_required", reason=LOGIN)
    for leaf in leaves:
        if isinstance(leaf, TimeoutError):
            return GenieOneReply(status="timeout", reason=TIMEOUT.format(seconds=deadline_s))
        if isinstance(leaf, McpError):
            return GenieOneReply(
                status="failed",
                reason=clean(f"Genie One refused the call (MCP error {leaf.error.code}): {leaf.error.message}"),
            )
        if isinstance(leaf, httpx.HTTPStatusError):
            code = leaf.response.status_code
            hint = " The app may lack the ai-gateway scope, or the user its consent." if code in (401, 403) else ""
            return GenieOneReply(status="failed", reason=f"Genie One answered HTTP {code}.{hint}")
        if isinstance(leaf, GenieOneToolError):
            return GenieOneReply(status="failed", reason=clean(str(leaf)))
    first = leaves[0] if leaves else err
    return GenieOneReply(
        status="failed", reason=clean(f"Genie One could not be reached: {type(first).__name__}: {first}")
    )


def _text(result: CallToolResult) -> str:
    return " ".join(c.text for c in result.content if isinstance(c, TextContent)).strip()


class GenieOneClient:
    def __init__(
        self,
        url: str | Callable[[], str],
        *,
        warehouse_id: str | None = None,
        poll_intervals: tuple[float, ...] = POLL_INTERVALS,
        deadline_s: float = DEADLINE_S,
        cancel_s: float = CANCEL_S,
        http_client: HttpClientFactory | None = None,
    ) -> None:
        self._url = url
        self.warehouse_id = warehouse_id
        self.poll_intervals = poll_intervals
        self.deadline_s = deadline_s
        self.cancel_s = cancel_s
        self._http_client: HttpClientFactory = http_client or _default_http_client

    @property
    def url(self) -> str:
        return self._url if isinstance(self._url, str) else self._url()

    def ask(self, question: str, token: str | None, withdrawn: threading.Event | None = None) -> GenieOneReply:
        """One Genie One turn as the user whose token this is; never raises. `withdrawn`, once set, cancels the turn
        at the next poll (our own Ask failed, so nobody will read the answer)."""
        started = time.monotonic()
        if not token:
            return GenieOneReply(status="unavailable", reason=NO_TOKEN)
        try:
            # its own event loop, in an empty context: a context copied from the request's carries the request
            # loop's async-library marker, and anyio refuses to start a loop under it
            reply = contextvars.Context().run(anyio.run, self._ask, question, token, withdrawn or threading.Event())
        except Exception as err:  # an MCP, HTTP or tool error: Genie One's side says why, ours is untouched
            reply = failure(err, token, self.deadline_s)
        reply.seconds = round(time.monotonic() - started, 2)
        if reply.status != "answered":
            log.warning("Genie One: %s: %s", reply.status, reply.reason)
        return reply

    def _waits(self) -> Iterator[float]:
        yield from self.poll_intervals
        while True:
            yield self.poll_intervals[-1] if self.poll_intervals else 1.0

    async def _ask(self, question: str, token: str, withdrawn: threading.Event) -> GenieOneReply:
        deadline = time.monotonic() + self.deadline_s
        timed_out = GenieOneReply(status="timeout", reason=TIMEOUT.format(seconds=self.deadline_s))
        with anyio.move_on_after(self.deadline_s):
            async with (
                self._http_client({"Authorization": f"Bearer {token}"}) as http,
                streamable_http_client(self.url, http_client=http) as (read, write, _),
                ClientSession(read, write, read_timeout_seconds=timedelta(seconds=CALL_TIMEOUT_S)) as session,
            ):
                await session.initialize()
                return await self._turn(session, question, deadline, withdrawn)
        return timed_out

    async def _call(
        self, session: ClientSession, name: str, arguments: dict[str, Any], meta: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        data, _ = await self._call_text(session, name, arguments, meta)
        return data

    async def _call_text(
        self, session: ClientSession, name: str, arguments: dict[str, Any], meta: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], str]:
        """The structured result and the text beside it (the poll's text marks the results it returns)."""
        result = await session.call_tool(name, arguments, meta=meta)
        if result.isError:
            raise GenieOneToolError(f"Genie One's {name} failed: {_text(result) or 'no detail'}")
        data = result.structuredContent
        if not isinstance(data, dict):
            raise GenieOneToolError(f"Genie One's {name} returned no structured result")
        return data, _text(result)

    async def _turn(
        self, session: ClientSession, question: str, deadline: float, withdrawn: threading.Event
    ) -> GenieOneReply:
        meta = {"warehouse_id": self.warehouse_id} if self.warehouse_id else None
        started = await self._call(session, "genie_ask", {"question": question}, meta)
        conversation_id = str(started.get("conversation_id") or "")
        response_id = str(started.get("response_id") or "")
        if not conversation_id or not response_id:
            raise GenieOneToolError("Genie One's genie_ask returned no conversation or response id")
        ids = {"conversation_id": conversation_id, "response_id": response_id}
        waits = self._waits()
        state: dict[str, Any] | None = None
        poll_text = ""
        with anyio.move_on_after(max(0.0, deadline - time.monotonic() - self.cancel_s)):
            while True:
                await anyio.sleep(next(waits))
                if withdrawn.is_set():
                    break
                polled, poll_text = await self._call_text(session, "genie_poll_response", ids)
                if polled.get("status") != "in_progress":
                    state = polled
                    break
        if state is None:
            with anyio.move_on_after(self.cancel_s):
                try:
                    await session.call_tool("genie_cancel_response", {"conversation_id": conversation_id})
                except Exception as err:  # best effort: the turn may already be over
                    log.info("Genie One: cancel not confirmed: %s", type(err).__name__)
            return GenieOneReply(
                status="failed" if withdrawn.is_set() else "timeout",
                reason=WITHDRAWN if withdrawn.is_set() else TIMEOUT.format(seconds=self.deadline_s),
                conversation_id=conversation_id,
                response_id=response_id,
            )
        reply = GenieOneReply(
            status="answered",
            summary=str(state.get("final_answer") or ""),
            deep_link=state.get("deep_link") if isinstance(state.get("deep_link"), str) else None,
            conversation_id=conversation_id,
            response_id=response_id,
        )
        status = str(state.get("status"))
        if status != "completed":
            reply.status = "failed"
            reply.reason = f"Genie One ended the turn as {status}."
        truncated: list[str] = []
        items = [i for i in state.get("query_items") or [] if isinstance(i, dict) and i.get("item_id")]
        for item in items[:MAX_QUERY_ITEMS]:
            result = await self._result(session, {**ids, "item_id": str(item["item_id"])}, waits)
            reply.sqls.append(str(item.get("sql") or ""))
            reply.row_sets.append(rows_of(result) if result.get("ready") else [])
            if result.get("truncated"):
                truncated.append(f"{len(result.get('rows') or [])} of {result.get('total_row_count') or 'more'}")
        reply.answer_tables = answer_tables(reply.summary)
        reply.not_returned = results_not_returned(reply.summary, poll_text)
        notes = [cited_but_not_returned(reply)]
        if truncated:
            notes.append(f"Genie One returned the first rows only ({', '.join(truncated)}).")
        if reply.status == "answered" and any(notes):
            reply.reason = " ".join(n for n in notes if n)
        return reply

    async def _result(
        self, session: ClientSession, arguments: dict[str, str], waits: Iterator[float]
    ) -> dict[str, Any]:
        """A query's rows; when the statement is not ready yet, poll once and ask again (inside the deadline)."""
        for _ in range(3):
            result = await self._call(session, "genie_get_query_result", arguments)
            if result.get("ready"):
                return result
            await anyio.sleep(next(waits))
            await self._call(
                session,
                "genie_poll_response",
                {"conversation_id": arguments["conversation_id"], "response_id": arguments["response_id"]},
            )
        return result
