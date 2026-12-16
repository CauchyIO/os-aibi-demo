"""Task dashboard_refresh: one bank's due dashboard schedules, refreshed, interpreted and mailed (CAU-2164).

In the job (`resources/dashboard_refresh.job.yml`, hourly) the state is the bank's Lakebase database, reached
as the job's run-as principal (its Postgres role, its token from `generate_database_credential` for
`--lakebase-endpoint`); the tiles run on the SQL warehouse named by `--warehouse-id` as that principal; the
model is Databricks-hosted Claude through Unity Gateway as that principal (CAU-2386); the
mail goes out through the `mailsender` service credential. On a laptop the state is the dev DuckDB file
(`data/out/app-state.duckdb`, or `--state-db`), the tiles run on DuckDB, the model is what `MODEL_PROVIDER`
(or `.env`) configures, and the
mail is written under `data/out/mail/`:

    uv run src/jobs/dashboard_refresh.py --bank cauchy                  # lists what is due, runs nothing
    uv run src/jobs/dashboard_refresh.py --bank cauchy --due-now --app-url http://localhost:5174

The deep link is the bank's app URL (`report.app_url` in `src/apps/<bank>/okr.yaml`) unless `--app-url`
names another, the local client for a laptop run. `--token-source none` writes instead of sending wherever it
runs. `src/` is found from `sys.argv[0]`, since the serverless runner defines no `__file__` (as in
`okr_report.py`); a nonzero exit, the task's failure, means a schedule failed and stays due.
"""

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[0]).resolve().parents[1]))

from bookdesk.adapters.graph_mail import MAIL_OUT_DIR, TOKEN_SOURCE_ENV, Delivery, deliver, select_token_source
from bookdesk.banks import okr_configs, query_catalog
from bookdesk.config import APP_STATE_DB
from bookdesk.dashboards.schedule import utc_iso
from bookdesk.dashboards.scheduled import run_due_schedules
from bookdesk.job_env import model_service, query_service
from bookdesk.profiles import PROFILE_KEYS, is_profile_key
from bookdesk.state.dashboard_store import DashboardStore
from bookdesk.state.db import StateDb, open_state_db
from bookdesk.state.migrate import require_migrated
from bookdesk.state.postgres import PostgresStateDb
from bookdesk.tracing import configure_tracing

TOKEN_SOURCES = ("auto", "none", "service-credential", "azure")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Refresh, interpret and mail one bank's due dashboard schedules.")
    parser.add_argument("--bank", required=True, choices=PROFILE_KEYS)
    parser.add_argument("--due-now", dest="due_now", action="store_true", help="run the due schedules; else list them")
    parser.add_argument("--warehouse-id", dest="warehouse_id", default="", help="the SQL warehouse; DuckDB when empty")
    parser.add_argument("--profile", default="", help="the Databricks CLI profile for a laptop run on acc")
    parser.add_argument(
        "--lakebase-endpoint", dest="lakebase_endpoint", default="", help="the Lakebase endpoint path; DuckDB if empty"
    )
    parser.add_argument("--database", default="", help="the bank's Lakebase database (book_desk_<bank>)")
    parser.add_argument("--state-db", dest="state_db", default="", help="the dev DuckDB state file")
    parser.add_argument("--app-url", dest="app_url", default="", help="the deep link's app; okr.yaml's when empty")
    parser.add_argument("--token-source", dest="token_source", default="auto", choices=TOKEN_SOURCES)
    parser.add_argument("--out-dir", dest="out_dir", default="", help="where an unsent mail is written")
    return parser.parse_args(argv)


def state_db(args: argparse.Namespace) -> StateDb:
    """Lakebase as the running principal, which never migrates (the app owns the schema); else the dev DuckDB."""
    if args.lakebase_endpoint:
        client = None
        if args.profile:
            from databricks.sdk import WorkspaceClient

            client = WorkspaceClient(profile=args.profile)
        db = PostgresStateDb.for_job(args.lakebase_endpoint, args.database or f"book_desk_{args.bank}", client)
        require_migrated(db)
        return db
    return open_state_db({"STATE_BACKEND": "duckdb"}, args.state_db or APP_STATE_DB)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    bank = args.bank
    assert is_profile_key(bank)  # argparse's choices
    queries = query_catalog()
    config = okr_configs(queries).get(bank)
    app_url = args.app_url or (config.report.app_url if config and config.report else "")
    db = state_db(args)
    store = DashboardStore(db)
    try:
        if not args.due_now:
            from datetime import UTC, datetime

            now = datetime.now(UTC)
            due = store.due_schedules(bank, now)
            print(f"dashboard_refresh: {bank}, state on {db.location}: {len(due)} schedule(s) due at {utc_iso(now)}")
            for sc in due:
                print(f"dashboard_refresh:   {sc.dashboard_id} due {sc.next_run_at} to {', '.join(sc.recipients)}")
            print("dashboard_refresh: listed only; --due-now runs them")
            return 0
        tracing = configure_tracing()
        environ = dict(os.environ)
        if args.token_source != "auto":
            environ[TOKEN_SOURCE_ENV] = args.token_source
        source = select_token_source(environ)
        out_dir = Path(args.out_dir) if args.out_dir else MAIL_OUT_DIR
        service = query_service(args.warehouse_id, queries, args.profile)
        model, model_source, off_reason = model_service(bank)
        print(
            f"dashboard_refresh: {bank}, state on {db.location}, queries on {service.source}, model {model.model}, "
            f"model from {model_source}, mail token from {type(source).__name__ if source else 'none (written)'}, "
            f"tracing {tracing}"
        )

        def send(subject: str, html: str, to: Sequence[str]) -> Delivery:
            return deliver(subject, html, list(to), token_source=source, environ=environ, out_dir=out_dir)

        try:
            outcomes = run_due_schedules(
                store,
                service,
                bank,
                okr=config,
                model=model,
                off_reason=off_reason,
                deliver=send,
                app_url=app_url,
                log=lambda line: print(f"dashboard_refresh: {line}"),
            )
        finally:
            service.close()
    finally:
        db.close()
    failed = [o for o in outcomes if o.action == "failed"]
    counts = {a: sum(1 for o in outcomes if o.action == a) for a in ("sent", "written", "already sent", "failed")}
    print(f"dashboard_refresh: {bank} done: " + ", ".join(f"{n} {a}" for a, n in counts.items()))
    return 1 if failed else 0


if __name__ == "__main__":
    # the serverless runner reads any SystemExit, SystemExit(0) included, as a failed task
    code = main()
    if code:
        sys.exit(code)
