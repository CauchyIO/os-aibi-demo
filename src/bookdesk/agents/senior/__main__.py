"""
`uv run python -m bookdesk.agents.senior --profile <bank> "question"`: one build by the senior analyst,
printing the specification, the note and the cost against the budget. The data and the model are the
environment's, as in the app: DuckDB files on the laptop, the acc warehouse when `DATABRICKS_WAREHOUSE_ID`
is set (with `DATABRICKS_CONFIG_PROFILE` naming the CLI profile); traces go where `configure_tracing`
says (`MLFLOW_TRACKING_URI`, `MLFLOW_EXPERIMENT_NAME`). `--save` keeps the dashboard in the state store
for `DEVELOPER_EMAIL` with its first run and the build's cost.
"""

from __future__ import annotations

import argparse
import sys

from bookdesk.agents.senior.analyst import SENIOR_BUDGET, senior_from_banks
from bookdesk.agents.senior.loop import BuildError
from bookdesk.agents.senior.save import save_build
from bookdesk.dashboards.spec import canonical_json
from bookdesk.profiles import PROFILE_KEYS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a dashboard specification from a question.")
    parser.add_argument("--profile", required=True, choices=PROFILE_KEYS, help="the bank")
    parser.add_argument("question", help="the question, in plain words")
    parser.add_argument("--owner", default="cli", help="who the build is for (recorded on the trace)")
    parser.add_argument("--save", action="store_true", help="save it for DEVELOPER_EMAIL and run it once")
    parser.add_argument("--json", action="store_true", help="print the specification as compact JSON")
    args = parser.parse_args(argv)

    from bookdesk.app import create_context

    ctx = create_context()
    try:
        analyst = senior_from_banks(ctx.service, ctx.model)
        try:
            result = analyst.build(bank=args.profile, owner=args.owner, question=args.question)
        except BuildError as err:
            print(f"build failed: {err}", file=sys.stderr)
            return 1
        spec = result.spec
        if args.json:
            print(canonical_json(spec))
        else:
            print(spec.model_dump_json(indent=2))
        print(f"\nnote: {result.note}")
        c, b = result.cost, SENIOR_BUDGET
        print(
            f"cost: {c.tool_calls}/{b.max_tool_calls} tool calls, {c.input_tokens:,}/{b.max_input_tokens:,} input "
            f"tokens, {c.output_tokens:,}/{b.max_output_tokens:,} output tokens, {c.seconds} s; "
            f"model {ctx.model.provider}/{ctx.model.model}; data {ctx.service.source}"
        )
        if args.save:
            dashboard, run = save_build(ctx.dashboards, ctx.service, result)
            print(f"saved: dashboard {dashboard.dashboard_id} for {dashboard.owner_email}")
            print(f"build run {run.run_id}: {run.status}, as of {run.as_of}")
    finally:
        ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
