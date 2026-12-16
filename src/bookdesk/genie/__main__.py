"""
One Ask answer from the command line, with a page context, recorded for the tests and the replay (CAU-2215):

    uv run python -m bookdesk.genie --profile <bank> "question" [--context page.json] [--record path.json]

`--context` reads a page context (`PageContext`, the camelCase JSON the Ask panel sends); `--record` writes the
model's turns, every statement with its rows and the answer to a JSON file that `test_ask_replay.py`
and `ASK_REPLAY` read (bookdesk/genie/replay.py). The data is DuckDB, or the warehouse when `DATABRICKS_WAREHOUSE_ID`
is set; the model is the app's (`.env` locally). Beside the dashboard team's `--route` recorder.

`--sql <file>` (CAU-2226) pins the SQL reply: the model is not asked for the SQL, the file's query is the reply (the
recorded turn says `"pinned": true`, with no tokens), and the summary turns are the model's. It records how the summary
behaves over one chosen query, as `tests/fixtures/ask_retry/` does for a query that returns the parts without the
difference.

`--compare` (CAU-2219) asks through the engine's own comparison (bookdesk/genie/compare.py): our Ask and Genie One live,
both as the user of the Databricks profile in `DATABRICKS_CONFIG_PROFILE` (its token goes to the warehouse and to Genie
One's Bearer, never to a file or the screen), waits for Genie One's side and records both sides, Genie One's every
query with its rows and the text it was asked. Run it on Databricks data (`DATABRICKS_WAREHOUSE_ID` set), so both sides
read the same tables on the same warehouse and their times compare:

    DATABRICKS_CONFIG_PROFILE=aibi-acc DATABRICKS_WAREHOUSE_ID=<id> uv run python -m bookdesk.genie --profile cauchy \
        --context page.json --compare --record tests/fixtures/genie_one/cauchy_pair.json "question"
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bookdesk.agents.dashboard_team.replay import RecordingModel, RecordingService
from bookdesk.api_types import GenieAnswer, PageContext
from bookdesk.app import create_query_service, genie_one_deadline, warehouse_locations
from bookdesk.banks import banks, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import user_token
from bookdesk.genie.compare import AskComparison
from bookdesk.genie.context import context_line
from bookdesk.genie.curated_genie import CuratedGenie
from bookdesk.genie.genie_one import GenieOneClient, GenieOneReply, genie_one_url
from bookdesk.genie.genie_service import GenieService
from bookdesk.genie.model_genie import ModelGenie
from bookdesk.genie.replay import recording_json
from bookdesk.model import ModelRequest, ModelResponse, ModelService, StructuredResponse, create_model_service
from bookdesk.model.model_service import Provider, T
from bookdesk.profiles import ProfileKey
from bookdesk.tracing import configure_tracing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bookdesk.genie")
    parser.add_argument("--profile", required=True)
    parser.add_argument("question")
    parser.add_argument("--context", type=Path, help="a page context as the Ask panel sends it (JSON)")
    parser.add_argument("--record", type=Path, help="write the turns, the statements' rows and the answer here")
    parser.add_argument("--compare", action="store_true", help="ask Genie One live too, as the profile's user")
    parser.add_argument("--sql", type=Path, help="pin the SQL reply to this file's query; the summary is the model's")
    args = parser.parse_args(argv)

    configure_tracing()
    context = PageContext.model_validate_json(args.context.read_text(encoding="utf-8")) if args.context else None
    service: Any = create_query_service(query_catalog(), DATA_OUT_DIR, os.environ)
    model: Any = create_model_service()
    if model.provider == "none":
        print("No model is configured (MODEL_PROVIDER=databricks or ANTHROPIC_API_KEY)", file=sys.stderr)
        return 2
    if args.sql:
        model = PinnedSql(model, args.sql.read_text(encoding="utf-8").strip())
    if args.record:
        service = RecordingService(service)
        model = RecordingModel(model)
    served = banks()
    curated = CuratedGenie(service, {key: b.questions for key, b in served.items()})
    ours = ModelGenie(service, model, curated)
    comparison: dict[str, Any] | None = None
    if args.compare:
        answer, comparison = compare(ours, args.profile, args.question, context)
    else:
        answer = ours.ask(args.profile, args.question, context)
    print(f"{answer.summary}\n\n{answer.sql}\n{len(answer.rows)} rows; model {answer.model}")
    if answer.note:
        print(f"note: {answer.note}")
    if args.record:
        if args.sql:  # the first turn was the pinned reply, not the model's
            model.turns[0]["pinned"] = True
        args.record.parent.mkdir(parents=True, exist_ok=True)
        args.record.write_text(
            recording_json(
                bank=args.profile,
                question=args.question,
                context=context,
                model=model.model,
                recorded_at=datetime.now(UTC).isoformat(timespec="seconds"),
                turns=model.turns,
                statements=service.statements,
                answer=answer,
                comparison=comparison,
            )
            + "\n",  # the hygiene baseline's end-of-file rule
            encoding="utf-8",
        )
        print(f"recorded {len(model.turns)} turns and {len(service.statements)} statements to {args.record}")
        print(json.dumps({"provider": answer.provider, "rows": len(answer.rows)}))
    return 0


class PinnedSql:
    """The app's model, except that the SQL reply is the pinned query (`--sql`, CAU-2226): `complete_json` returns it
    without asking the model; `complete`, the summary, is the model's."""

    def __init__(self, inner: ModelService, sql: str) -> None:
        self.inner = inner
        self.sql = sql

    @property
    def provider(self) -> Provider:
        return self.inner.provider

    @property
    def model(self) -> str:
        return self.inner.model

    def complete(self, req: ModelRequest) -> ModelResponse:
        return self.inner.complete(req)

    def complete_json(self, req: ModelRequest, schema: type[T]) -> StructuredResponse[T]:
        value = schema.model_validate({"sql": self.sql, "note": "The query was pinned for the recording."})
        return StructuredResponse(value=value, input_tokens=0, output_tokens=0)


class _KeptReply:
    """The live Genie One client, keeping its last reply: the record keeps every query's rows, the side the last."""

    def __init__(self, client: GenieOneClient) -> None:
        self.client = client
        self.reply: GenieOneReply | None = None

    def ask(self, question: str, token: str | None, withdrawn: threading.Event | None = None) -> GenieOneReply:
        self.reply = self.client.ask(question, token, withdrawn)
        return self.reply


def compare(
    ours: GenieService, profile: ProfileKey, question: str, context: PageContext | None
) -> tuple[GenieAnswer, dict[str, Any]]:
    """Our answer and Genie One's, through the engine's comparison, as the profile's user; Genie One waited for."""
    from databricks.sdk import WorkspaceClient

    workspace = WorkspaceClient()
    token = workspace.config.authenticate().get("Authorization", "").removeprefix("Bearer ").strip()
    if not token:
        raise SystemExit("The Databricks profile gave no token to ask Genie One with")
    user_token.set(token)  # the warehouse's queries and Genie One's Bearer: the profile's user, as on the app
    settings = replace(banks()[profile].genie_one, compare=True)
    catalogs, _ = warehouse_locations(os.environ)
    deadline = genie_one_deadline(os.environ)
    live = _KeptReply(
        GenieOneClient(
            genie_one_url(workspace.config.host or ""),
            warehouse_id=os.environ.get("DATABRICKS_WAREHOUSE_ID"),
            deadline_s=deadline,
        )
    )
    comparison = AskComparison(ours, live, {profile: settings}, catalogs)
    compared = comparison.ask(profile, question, context)
    genie = comparison.answers.wait(compared.comparison.genie_answer_id, deadline + 30)
    if genie is None or live.reply is None:
        raise SystemExit("Genie One's side did not end")
    print(f"Book Desk {compared.comparison.book_desk.seconds} s; Genie One {genie.status} in {genie.seconds} s")
    print(genie.summary or genie.reason or "")
    print(
        f"Genie One returned {len(live.reply.sqls)} queries; results its answer cites but did not return: "
        f"{live.reply.not_returned or 'none'}"
    )
    answer = GenieAnswer(**compared.model_dump(by_alias=False, exclude={"comparison"}))
    return answer, {
        "genieMode": settings.mode,
        "preamble": settings.preamble if settings.mode == "preamble" else None,
        "asked": settings.question_for_genie(question, context_line(context) if context else None),
        "bookDesk": compared.comparison.book_desk.model_dump(by_alias=True),
        "genie": genie.model_dump(by_alias=True),
        "sqls": live.reply.sqls,
        "rowSets": live.reply.row_sets,
        "answerTables": live.reply.answer_tables,
        "notReturned": live.reply.not_returned,
        "responseId": live.reply.response_id,
        "conversationId": live.reply.conversation_id,
    }


if __name__ == "__main__":
    raise SystemExit(main())
