"""Task okr_report: one bank's daily OKR mail, built by `bookdesk.okr.report`, sent by `bookdesk.adapters.graph_mail`.

In the job (`resources/okr_report.job.yml`) the queries run on the SQL warehouse named by
`--warehouse-id` against `book_desk_<bank>.<bank>` as the job's run-as identity, the model is
Databricks-hosted Claude through Unity Gateway as that identity (CAU-2386), and the
mail goes out through the `mailsender` service credential. On a laptop the queries run on DuckDB
(`data/out/<bank>.duckdb`), the model is what `MODEL_PROVIDER` (or `.env`) configures, and the mail is written under
`data/out/mail/` unless `MAIL_TOKEN_SOURCE=azure` after `az login`:

    npm run okr:email -- --bank cauchy --to victor@cauchy.io
    uv run python src/jobs/okr_report.py --bank cauchy
    uv run python src/jobs/okr_report.py --bank cauchy --warehouse-id <id> --profile aibi-acc   # acc data, laptop

`--token-source none` writes instead of sending wherever it runs (a verify run on acc while the
service credential is absent); `--out-dir` says where. Without `--to` the recipients are the
bank's `report.recipients` in `src/apps/<bank>/okr.yaml`; without `--as-of` the month is the
window's end, the month the app's OKR pages show. `src/` is found from `sys.argv[0]`, since
the serverless runner defines no `__file__` (as in `send_mail.py`).
"""

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[0]).resolve().parents[1]))

from bookdesk.adapters.graph_mail import MAIL_OUT_DIR, TOKEN_SOURCE_ENV, deliver
from bookdesk.agents.narrator import Narrator
from bookdesk.banks import okr_configs, query_catalog
from bookdesk.job_env import model_service, query_service
from bookdesk.okr.report import build_report
from bookdesk.profiles import PROFILE_KEYS, is_profile_key
from bookdesk.tracing import configure_tracing

TOKEN_SOURCES = ("auto", "none", "service-credential", "azure")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build and send one bank's daily OKR mail.")
    parser.add_argument("--bank", required=True, choices=PROFILE_KEYS)
    parser.add_argument("--to", default="", help="comma-separated recipients; the configuration's when empty")
    parser.add_argument(
        "--as-of", dest="as_of", default="", help="the month judged (2026-09); the window's end if empty"
    )
    parser.add_argument("--warehouse-id", dest="warehouse_id", default="", help="the SQL warehouse; DuckDB when empty")
    parser.add_argument("--profile", default="", help="the Databricks CLI profile for a laptop run on the warehouse")
    parser.add_argument("--token-source", dest="token_source", default="auto", choices=TOKEN_SOURCES)
    parser.add_argument("--out-dir", dest="out_dir", default="", help="where an unsent mail is written")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    tracing = configure_tracing()
    bank = args.bank
    assert is_profile_key(bank)  # argparse's choices
    queries = query_catalog()
    config = okr_configs(queries).get(bank)
    if config is None:
        print(f"okr_report: no src/apps/{bank}/okr.yaml", file=sys.stderr)
        return 1
    service = query_service(args.warehouse_id, queries, args.profile)
    model, model_source, off_reason = model_service(bank)
    print(
        f"okr_report: {bank}, queries on {service.source}, model {model.model}, "
        f"model from {model_source}, tracing {tracing}"
    )
    zone = ZoneInfo(config.report.timezone if config.report else "UTC")
    try:
        mail = build_report(
            config,
            lambda key, parameters: service.run_query(bank, key, parameters),
            Narrator(model, off_reason) if off_reason else Narrator(model),
            today=datetime.now(zone).date(),
            as_of=args.as_of or None,
            recipients=[a for a in args.to.split(",") if a.strip()] or None,
            progress=lambda line: print(f"okr_report: {line}"),
        )
    finally:
        service.close()
    environ = dict(os.environ)
    if args.token_source != "auto":
        environ[TOKEN_SOURCE_ENV] = args.token_source
    delivery = deliver(
        mail.subject,
        mail.html,
        mail.recipients,
        [mail.attachment],
        environ=environ,
        out_dir=Path(args.out_dir) if args.out_dir else MAIL_OUT_DIR,
    )
    print(
        f"okr_report: '{mail.subject}' to {len(mail.recipients)} recipient(s), {len(mail.sections)} domains, "
        f"body {len(mail.html.encode('utf-8'))} bytes, attachment {len(mail.attachment[1])} bytes; "
        f"model {mail.calls} call(s), {mail.input_tokens} input and {mail.output_tokens} output tokens; "
        f"{delivery.line()}"
    )
    return 0


if __name__ == "__main__":
    # the serverless runner reads any SystemExit, SystemExit(0) included, as a failed task
    code = main()
    if code:
        sys.exit(code)
