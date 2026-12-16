"""
A fake Genie One MCP server for the tests (CAU-2218): the JSON-RPC of MCP's streamable HTTP transport,
answered in process through `httpx.MockTransport`, so no test opens a socket. It speaks the four tools
the live server lists on acc (`genie_ask`, `genie_poll_response`, `genie_get_query_result`,
`genie_cancel_response`; their schemas were read with a read-only `tools/list` on 2026-10-20), records
every call with its Authorization header and `_meta`, and can be told to fail in each way the client
must survive: a JSON-RPC error (-32042 among them), a tool error, an HTTP status, a turn that never ends.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

TOOLS = ("genie_ask", "genie_poll_response", "genie_get_query_result", "genie_cancel_response")
CONVERSATION = "conv-1"
RESPONSE = "resp-1"
DEEP_LINK = "https://adb-1234567890123456.7.azuredatabricks.net/genie/one/conv-1?o=1234567890123456"


@dataclass
class QueryItem:
    item_id: str
    sql: str
    columns: list[dict[str, str]]
    rows: list[list[str]]
    truncated: bool = False


@dataclass
class FakeGenieOne:
    final_answer: str = "There are **9,157** active customers."
    items: list[QueryItem] = field(
        default_factory=lambda: [
            QueryItem(
                "pub_1_output",
                "SELECT COUNT(*) AS active FROM book_desk_cauchy.cauchy.customers WHERE churned_date IS NULL",
                [{"name": "active", "type_text": "BIGINT"}],
                [["9157"]],
            )
        ]
    )
    polls_in_progress: int = 1  # polls answered in_progress before the turn completes
    final_status: str = "completed"
    never_finishes: bool = False
    rpc_error: dict[str, Any] | None = None  # a JSON-RPC error genie_ask answers with
    tool_error: str | None = None  # an isError result genie_poll_response answers with
    http_status: int | None = None  # every request answered with this status
    # the results the completed poll's text marks as returned (`<!-- begin:query_… -->`, as the live text does)
    returned_results: list[str] = field(default_factory=list)
    on_ask: Callable[[], object] | None = None  # runs inside genie_ask (the parallelism test's barrier)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    metas: list[dict[str, Any] | None] = field(default_factory=list)
    authorizations: list[str | None] = field(default_factory=list)
    _polls: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def http_client(self, headers: dict[str, str]) -> httpx.AsyncClient:
        """The client factory GenieOneClient takes: every request goes to `handle`, none to the network."""
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle), headers=headers)

    def handle(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            self.authorizations.append(request.headers.get("authorization"))
        if self.http_status is not None:
            return httpx.Response(self.http_status, json={"error": "refused"})
        if request.method != "POST":
            return httpx.Response(405)
        message = json.loads(request.content)
        if "id" not in message:  # a notification
            return httpx.Response(202)
        method = message["method"]
        if method == "initialize":
            return self._result(
                message,
                {
                    "protocolVersion": message["params"]["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "genie_chat", "version": "1.0.0"},
                },
            )
        if method == "tools/list":
            return self._result(
                message, {"tools": [{"name": name, "inputSchema": {"type": "object"}} for name in TOOLS]}
            )
        if method == "tools/call":
            params = message["params"]
            return self._tool(message, params["name"], params.get("arguments") or {}, params.get("_meta"))
        return self._error(message, -32601, f"no method {method}")

    def _tool(
        self, message: dict[str, Any], name: str, arguments: dict[str, Any], meta: dict[str, Any] | None
    ) -> httpx.Response:
        with self._lock:
            self.calls.append((name, arguments))
            self.metas.append(meta)
        if name == "genie_ask":
            if self.on_ask:
                self.on_ask()
            if self.rpc_error:
                return self._error(
                    message, self.rpc_error["code"], self.rpc_error["message"], self.rpc_error.get("data")
                )
            return self._structured(
                message, {"conversation_id": CONVERSATION, "response_id": RESPONSE, "status": "in_progress"}
            )
        if name == "genie_poll_response":
            if self.tool_error:
                return self._result(message, {"content": [{"type": "text", "text": self.tool_error}], "isError": True})
            self._polls += 1
            if self.never_finishes or self._polls <= self.polls_in_progress:
                return self._structured(
                    message,
                    {
                        "conversation_id": CONVERSATION,
                        "response_id": RESPONSE,
                        "status": "in_progress",
                        "progress_steps": ["Thinking"],
                    },
                )
            return self._structured(
                message,
                {
                    "conversation_id": CONVERSATION,
                    "response_id": RESPONSE,
                    "status": self.final_status,
                    "deep_link": DEEP_LINK,
                    "final_answer": self.final_answer,
                    "query_items": [{"item_id": i.item_id, "sql": i.sql} for i in self.items],
                },
                "".join(f"\n<!-- begin:{r} -->\n<!-- end:{r} -->" for r in self.returned_results),
            )
        if name == "genie_get_query_result":
            item = next(i for i in self.items if i.item_id == arguments["item_id"])
            return self._structured(
                message,
                {
                    "conversation_id": CONVERSATION,
                    "response_id": RESPONSE,
                    "item_id": item.item_id,
                    "statement_state": "SUCCEEDED",
                    "ready": True,
                    "columns": item.columns,
                    "rows": item.rows,
                    "total_row_count": len(item.rows) * (10 if item.truncated else 1),
                    "truncated": item.truncated,
                },
            )
        if name == "genie_cancel_response":
            return self._structured(message, {"conversation_id": CONVERSATION, "status": "cancellation_requested"})
        return self._error(message, -32602, f"unknown tool {name}")

    @staticmethod
    def _result(message: dict[str, Any], result: dict[str, Any]) -> httpx.Response:
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})

    def _structured(self, message: dict[str, Any], data: dict[str, Any], marks: str = "") -> httpx.Response:
        return self._result(
            message, {"content": [{"type": "text", "text": json.dumps(data) + marks}], "structuredContent": data}
        )

    @staticmethod
    def _error(message: dict[str, Any], code: int, text: str, data: Any = None) -> httpx.Response:
        error: dict[str, Any] = {"code": code, "message": text}
        if data is not None:
            error["data"] = data
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "error": error})
