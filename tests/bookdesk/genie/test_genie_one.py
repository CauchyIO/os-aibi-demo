"""The Genie One MCP client against the fake server (tests/bookdesk/genie/fake_mcp.py): no network, no model."""

from __future__ import annotations

import pytest

from bookdesk.genie.genie_one import (
    CALL_TIMEOUT_S,
    DEADLINE_S,
    LOGIN,
    NO_TOKEN,
    GenieOneClient,
    answer_tables,
    genie_one_url,
    results_not_returned,
    rows_of,
)

from .fake_mcp import CONVERSATION, RESPONSE, FakeGenieOne, QueryItem

pytestmark = pytest.mark.unit

URL = "https://adb-1.2.azuredatabricks.net/ai-gateway/mcp-services/system.ai.genie_one_mcp"


def test_one_call_waits_long_enough_and_the_deadline_still_bounds_the_turn() -> None:
    # 30 s failed a live turn on acc with ReadTimeout (CAU-2249); the turn's deadline stays the outer bound
    assert 120.0 <= CALL_TIMEOUT_S < DEADLINE_S


def client(fake: FakeGenieOne, deadline_s: float = 5.0, cancel_s: float = 0.1) -> GenieOneClient:
    return GenieOneClient(
        URL,
        warehouse_id="wh-1",
        poll_intervals=(0.01,),
        deadline_s=deadline_s,
        cancel_s=cancel_s,
        http_client=fake.http_client,
    )


def test_the_url_is_unity_gateways_genie_one_endpoint() -> None:
    assert genie_one_url("adb-1.2.azuredatabricks.net") == URL
    assert genie_one_url("https://adb-1.2.azuredatabricks.net/") == URL


def test_a_turn_asks_polls_one_at_a_time_then_reads_each_querys_rows_as_the_user() -> None:
    fake = FakeGenieOne(polls_in_progress=2)
    reply = client(fake).ask("How many active customers?", "user-token")
    assert reply.status == "answered" and reply.reason is None
    assert fake.names() == [
        "genie_ask",
        "genie_poll_response",
        "genie_poll_response",
        "genie_poll_response",
        "genie_get_query_result",
    ]
    assert fake.calls[0][1] == {"question": "How many active customers?"}  # only what the live schema takes
    assert fake.metas[0] == {"warehouse_id": "wh-1"}  # the app's warehouse, through _meta
    assert fake.calls[1][1] == {"conversation_id": CONVERSATION, "response_id": RESPONSE}
    assert fake.calls[-1][1] == {"conversation_id": CONVERSATION, "response_id": RESPONSE, "item_id": "pub_1_output"}
    assert set(fake.authorizations) == {"Bearer user-token"}  # the forwarded token, on every request
    assert reply.summary == "There are **9,157** active customers."
    assert reply.sql.startswith("SELECT COUNT(*)") and reply.rows == [{"active": 9157}]
    assert reply.deep_link and reply.conversation_id == CONVERSATION


def test_the_waits_start_at_one_second_and_back_off_to_five() -> None:
    waits = GenieOneClient(URL)._waits()
    assert [next(waits) for _ in range(6)] == [1.0, 2.0, 3.0, 5.0, 5.0, 5.0]


def test_every_query_of_the_turn_is_read_and_the_last_is_shown() -> None:
    fake = FakeGenieOne(
        items=[
            QueryItem(
                "pub_1_output",
                "SELECT 1 AS a FROM book_desk_cauchy.cauchy.accounts",
                [{"name": "a", "type_text": "INT"}],
                [["1"]],
            ),
            QueryItem(
                "pub_2_output",
                "SELECT product, SUM(b) AS b FROM book_desk_cauchy.cauchy.accounts GROUP BY 1",
                [{"name": "product", "type_text": "STRING"}, {"name": "b", "type_text": "DECIMAL(38,2)"}],
                [["savings", "1234.50"]],
                truncated=True,
            ),
        ]
    )
    reply = client(fake).ask("q", "user-token")
    assert len(reply.sqls) == 2 and reply.rows == [{"product": "savings", "b": 1234.5}]
    assert reply.reason == "Genie One returned the first rows only (1 of 10)."


def test_rows_are_typed_from_the_columns_type_text() -> None:
    result = {
        "columns": [{"name": "n", "type_text": "BIGINT"}, {"name": "x", "type_text": "DOUBLE"}, {"name": "s"}],
        "rows": [["3", "0.5", "a"], [None, "bad", "b"]],
    }
    assert rows_of(result) == [{"n": 3, "x": 0.5, "s": "a"}, {"n": None, "x": "bad", "s": "b"}]


def test_minus_32042_is_a_stated_sign_in_reason() -> None:
    fake = FakeGenieOne(rpc_error={"code": -32042, "message": "URL elicitation required", "data": {"elicitations": []}})
    reply = client(fake).ask("q", "user-token")
    assert (reply.status, reply.reason) == ("login_required", LOGIN)


def test_another_rpc_error_says_what_genie_one_said() -> None:
    fake = FakeGenieOne(rpc_error={"code": -32603, "message": "Internal error"})
    reply = client(fake).ask("q", "user-token")
    assert reply.status == "failed" and reply.reason == "Genie One refused the call (MCP error -32603): Internal error"


def test_a_tool_error_and_a_failed_turn_are_stated() -> None:
    assert client(FakeGenieOne(tool_error="warehouse stopped")).ask("q", "user-token").reason == (
        "Genie One's genie_poll_response failed: warehouse stopped"
    )
    failed = client(FakeGenieOne(final_status="failed")).ask("q", "user-token")
    assert (failed.status, failed.reason) == ("failed", "Genie One ended the turn as failed.")


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_names_the_scope(status: int) -> None:
    token = "eyJ-a-forwarded-user-token-of-some-length"
    reply = client(FakeGenieOne(http_status=status)).ask("q", token)
    assert (
        reply.status == "failed" and f"HTTP {status}" in (reply.reason or "") and "ai-gateway" in (reply.reason or "")
    )
    assert token not in (reply.reason or "")


def test_a_turn_past_the_deadline_is_cancelled_and_says_it_timed_out() -> None:
    fake = FakeGenieOne(never_finishes=True)
    reply = client(fake, deadline_s=0.4, cancel_s=0.1).ask("q", "user-token")
    assert (
        reply.status == "timeout"
        and reply.reason == "Genie One gave no answer within 0.4 s; the question was cancelled."
    )
    assert fake.names()[-1] == "genie_cancel_response" and fake.calls[-1][1] == {"conversation_id": CONVERSATION}
    assert reply.seconds < 2


def test_without_a_user_token_nothing_is_called() -> None:
    fake = FakeGenieOne()
    reply = client(fake).ask("q", None)
    assert (reply.status, reply.reason) == ("unavailable", NO_TOKEN) and fake.calls == []


# a final answer as Genie One writes it when a Genie space ran the query (read live on acc, 2026-10-21, CAU-2219)
SPACE_ANSWER = (
    "## About € 8,1 mln. moved\n\nCustomers moved **€ 8.087.805** in **401 transfers**. "
    "[Query Result](https://adb-1.2.azuredatabricks.net/one/chat/threads/c?o=1#embed-query_ab12cd) "
    "[Cauchy Bank · Ask the book](https://adb-1.2.azuredatabricks.net/genie/rooms/r?o=1)\n\n"
    "| txn_count | total_outflow_eur |\n| --- | --- |\n| 401 | 8087805.0 |\n\nOnly ledger transfers count."
)
SHOW_TABLES = QueryItem(
    "pub_2_output", "SHOW TABLES IN `book_desk_cauchy`.`cauchy`", [{"name": "tableName"}], [["accounts"]]
)


def test_an_answer_from_a_query_genie_one_does_not_return_shows_its_table_and_says_so() -> None:
    fake = FakeGenieOne(final_answer=SPACE_ANSWER, items=[SHOW_TABLES])
    reply = client(fake).ask("How much moved?", "user-token")
    assert reply.status == "answered" and reply.not_returned == ["query_ab12cd"]
    assert reply.rows == [{"txn_count": 401, "total_outflow_eur": 8087805.0}]  # the answer's table, not SHOW TABLES
    assert reply.sql == SHOW_TABLES.sql and reply.row_sets == [[{"tableName": "accounts"}]]
    assert reply.evidence == [[{"tableName": "accounts"}], reply.rows]
    assert reply.reason == (
        "Genie showed a table but not the query behind it: the rows are that table. "
        "The SQL shown is a check query it ran itself."
    )


def test_an_embedded_result_the_turn_returned_needs_no_note_and_shows_its_query() -> None:
    fake = FakeGenieOne(final_answer=SPACE_ANSWER, items=[SHOW_TABLES], returned_results=["query_ab12cd"])
    reply = client(fake).ask("How much moved?", "user-token")
    assert reply.not_returned == [] and reply.reason is None
    assert reply.rows == [{"tableName": "accounts"}]


def test_without_any_query_and_without_a_table_the_reason_says_what_is_missing() -> None:
    answer = "Customers moved € 8.087.805. [Query Result](https://h/one/chat/threads/c#embed-query_ab12cd)"
    reply = client(FakeGenieOne(final_answer=answer, items=[])).ask("How much moved?", "user-token")
    assert reply.rows == [] and reply.sqls == []
    assert reply.reason == "Genie answered from a query it did not return, and showed no table of it."


def test_the_final_answers_tables_are_read_as_rows_with_their_figures() -> None:
    text = "x\n\n| month | balance | share | label |\n| --- | ---: | --- | --- |\n"
    text += "| 2026-09 | 9.5894E8 | 0.413 | true |\n"
    assert answer_tables(text) == [[{"month": "2026-09", "balance": 958940000.0, "share": 0.413, "label": "true"}]]
    assert answer_tables("no table | here") == []
    assert results_not_returned("a #embed-query_a1 b #embed-query_b2 #embed-query_a1", "<!-- begin:query_b2 -->") == [
        "query_a1"
    ]
