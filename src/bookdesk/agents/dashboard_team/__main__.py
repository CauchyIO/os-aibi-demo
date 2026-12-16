"""
One team build from the command line, with its status lines as they happen:

    uv run python -m bookdesk.agents.dashboard_team --profile <bank> "question" \
        [--answer "question::answer" ...] [--record path.json] [--route]

`--route` runs only the build's first step (CAU-2210): the interpreter's brief, or the chat answer when it
chose one; the recording's outcome is then `read` or `answer`. `--answer` replies to the questions a first run
asked (may_ask is then off); `--record` writes the model's turns and every statement's rows to a JSON file the
tests and the replay mode read. The data is DuckDB, or the warehouse when `DATABRICKS_WAREHOUSE_ID` is set; the
model is the app's (`.env` locally).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bookdesk.agents.dashboard_team.brief import Brief
from bookdesk.agents.dashboard_team.orchestrator import team_from_banks
from bookdesk.agents.dashboard_team.replay import RecordingModel, RecordingService
from bookdesk.app import create_query_service
from bookdesk.banks import query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.dashboards.builder import Answer, BuildEvent, BuildResult, ChatAnswer, Clarification
from bookdesk.dashboards.spec import BUILD_BUDGET
from bookdesk.model import create_model_service
from bookdesk.model.tool_use import as_tool_model
from bookdesk.tracing import configure_tracing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bookdesk.agents.dashboard_team")
    parser.add_argument("--profile", required=True)
    parser.add_argument("question")
    parser.add_argument("--answer", action="append", default=[], help='"question::answer", once per question')
    parser.add_argument("--record", type=Path, help="write the turns and the statements' rows to this JSON file")
    parser.add_argument("--route", action="store_true", help="only the first step: the brief, or the chat answer")
    args = parser.parse_args(argv)

    import os

    configure_tracing()
    service: Any = create_query_service(query_catalog(), DATA_OUT_DIR, os.environ)
    model: Any = create_model_service()
    tool_model = as_tool_model(model)
    if tool_model is None:
        print("No model is configured (MODEL_PROVIDER=databricks or ANTHROPIC_API_KEY)", file=sys.stderr)
        return 2
    if args.record:
        service = RecordingService(service)
        model = RecordingModel(tool_model)
    answers = [Answer(question=q, answer=a) for q, _, a in (s.partition("::") for s in args.answer)]
    team = team_from_banks(service, model)

    def progress(event: BuildEvent) -> None:
        spent = event.spent
        cost = f"  [{spent.input_tokens:,} in, {spent.output_tokens:,} out, {spent.seconds:.0f} s]" if spent else ""
        print(f"round {event.round} {event.agent:<12} {event.text}{cost}", flush=True)

    def record(outcome: str) -> None:
        if not args.record:
            return
        args.record.write_text(
            json.dumps(
                {
                    "bank": args.profile,
                    "question": args.question,
                    "answers": [a.model_dump() for a in answers],
                    "model": tool_model.model,
                    "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "outcome": outcome,
                    "turns": model.turns,
                    "statements": service.statements,
                },
                ensure_ascii=False,
                indent=1,
                default=str,
            ),
            encoding="utf-8",
        )
        print(f"recorded {len(model.turns)} turns and {len(service.statements)} statements to {args.record}")

    if args.route:
        try:
            routed = team.route(
                bank=args.profile,
                owner="cli@localhost",
                question=args.question,
                answers=answers,
                may_ask=not answers,
                progress=progress,
            )
        except Exception as err:
            record(f"failed: {type(err).__name__}")
            raise
        if isinstance(routed, Brief):
            print(f"\nform: {routed.form} ({routed.form_reason})\n{routed.reading}")
            record("read")
        elif isinstance(routed, ChatAnswer):
            print(f"\nform: answer ({routed.reason})\n{routed.answer.summary}\n{routed.answer.sql}")
            print(f"{len(routed.answer.rows)} rows; {routed.cost.seconds} s")
            record("answer")
        else:
            print(f"\n{routed.note}")
            record("questions")
        return 0

    try:
        result = team.build(
            bank=args.profile,
            owner="cli@localhost",
            question=args.question,
            answers=answers,
            may_ask=not answers,
            progress=progress,
        )
        b = BUILD_BUDGET
        c = result.cost
        print(
            f"\ncost: {c.tool_calls}/{b.max_tool_calls} tool calls, {c.input_tokens:,}/{b.max_input_tokens:,} input, "
            f"{c.output_tokens:,}/{b.max_output_tokens:,} output tokens, {c.seconds} s of {b.max_seconds:g}"
        )
        for a in result.agents:
            print(
                f"  {a.agent:<12} runs {a.runs}, {a.tool_calls} tool calls, {a.input_tokens:,} in, "
                f"{a.output_tokens:,} out, {a.seconds} s"
            )
        if isinstance(result, ChatAnswer):
            print(f"\nanswered in the chat ({result.reason})\n{result.answer.summary}\n{result.answer.sql}")
        elif isinstance(result, BuildResult):
            review = result.review
            print(f"\n{result.spec.title}\nrounds {result.rounds}; review {review.verdict if review else '-'}")
            if review:
                print(f"stopped by {review.stopped_by}; {review.send_backs} send-backs; {review.summary}")
                for f in review.open_findings:
                    print(f"  open: [{f.severity}] {f.owner}: {f.text}")
            for t in result.spec.tiles:
                print(f"  {t.tile_id:<28} {t.chart:<14} {t.query_key or 'sql'}  “{t.title}”")
        elif isinstance(result, Clarification):
            print(f"\n{result.note}")
            for q in result.questions:
                print(f"  ? {q.question}  (default: {q.default})")
    except Exception as err:
        record(f"failed: {type(err).__name__}")
        raise
    record("succeeded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
