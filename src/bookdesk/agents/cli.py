"""
`uv run python -m bookdesk.agents.cli --profile <bank> --as-of 2026-01`: run every agent once through
its ResponsesAgent face (`AgentRunner.run_all`), print the findings, the threads the run resolved and
what the model cost. The same entry a Databricks job calls.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bookdesk.app import create_context
from bookdesk.profiles import PROFILE_KEYS, ProfileKey, is_profile_key


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Book Desk agents once.")
    parser.add_argument("--profile", help=f"one of {', '.join(PROFILE_KEYS)}; every bank when omitted")
    parser.add_argument("--as-of", dest="as_of", help="the month to evaluate as of, like 2026-01")
    parser.add_argument(
        "--state-db", dest="state_db", help="the findings store to write (default: data/out/app-state.duckdb)"
    )
    parser.add_argument(
        "--reports-dir", dest="reports_dir", help="where the HTML reports go (default: data/out/reports)"
    )
    args = parser.parse_args(argv)
    profiles: list[ProfileKey] = [args.profile] if is_profile_key(args.profile) else PROFILE_KEYS
    ctx = create_context(
        state_db=Path(args.state_db) if args.state_db else None,
        reports_dir=Path(args.reports_dir) if args.reports_dir else None,
    )
    try:
        for profile in profiles:
            results = ctx.runner.run_all(profile, args.as_of)
            for r in results:
                if r.error:
                    print(f"[{profile}] {r.agent_key}: ERROR {r.error}")
                for f in r.findings:
                    print(f"[{profile}] {r.agent_key} {f.severity.upper()}: {f.title}")
                    print(f"    -> {f.report_path} (by {f.authored_by})")
                for f in r.resolved:
                    if f.resolution:
                        print(f"[{profile}] {r.agent_key} RESOLVED {f.thread_key}: {f.resolution.sentence}")
                if not r.error and not r.findings and not r.resolved:
                    print(f"[{profile}] {r.agent_key}: nothing new")
        narrator = ctx.narrator
        print(
            f"model: {ctx.model.provider}/{ctx.model.model}; {narrator.calls} call(s), "
            f"{narrator.input_tokens} input tokens, {narrator.output_tokens} output tokens"
        )
    finally:
        ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
