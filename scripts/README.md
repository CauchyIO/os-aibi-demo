# scripts

Standalone helpers that are not part of the app or the data package.

| Script | What it does | Run |
|---|---|---|
| `setup_acc.py` | Prepares the acc workspace: the catalog `book_desk_cauchy` with its data schema and the volume `raw` (no catalog keeps a model key since CAU-2386: the app calls Claude through Unity Gateway); the grants for the principals given; with `--job-principal`, the mail jobs' run-as service principal's grants instead (no volume; `CAN_USE` on the warehouse, `CAN_READ` on the bundle's synced files folder; CAU-2211, `docs/RUNBOOK.md` § Email); a metadata probe of the secret. Dry run by default (CAU-2172) | `uv run scripts/setup_acc.py --profile aibi-acc [--apply] [--part <name>] [--grant <principal>] [--job-principal] [--warehouse <name>] [--bundle-files <path>] [--rotate] [--env-file <path>] [--storage-root <url>]` |
| `publish_data.py` | Publishes one bank's generated data to its catalog on acc: the Parquet files to the volume `book_desk_<bank>.<bank>.raw`, one Delta table per table by `CREATE OR REPLACE TABLE ... AS SELECT * FROM read_files(...)` on the serverless warehouse, the three views from `bankgen.load.VIEWS`, and the row counts against the DuckDB file. Generates with `bankgen` when `data/out/<bank>` is missing. Dry run by default; a second apply finds everything in place (CAU-2160) | `uv run scripts/publish_data.py --profile aibi-acc --bank cauchy [--warehouse <id or name>] [--apply] [--force] [--part <name>] [--out <dir>]`, or `npm run data:publish -- ...` in `src/` |
| `qualify-queries.mjs` | Qualifies the SQL under `config/queries/` for the warehouse; not needed since CAU-2160 (unqualified files, the statement's catalog and schema) | `node scripts/qualify-queries.mjs` |
| `thumbnails.mjs` | Each app's thumbnail for the Databricks Apps page: the bank's official file (its square mark `<bank>-mark.png` when its folder has one, else `<bank>-logo.svg`), unchanged and centred on its skin's `--bank-band`, 640×360 under 250 KB, into `resources/thumbnails/<bank>.png`; `setup_acc_apps.py --apply` uploads them (CAU-2216) | `node scripts/thumbnails.mjs [--only <bank>]` |
| `screenshots.mjs` | Every page of the app in real Chrome, three viewports; `playwright-core` comes from the client tooling in `src/` | `npm run screenshots` in `src/` |
| `build_apps.py` | Builds each app folder `src/apps/<bank>/` in place before a deploy: the bank's client into `dist/` (`npm run build` in `src/`), the engine's wheel into `wheels/` and a `requirements.txt` naming it with the `uv.lock` pins (CAU-2158, replacing `stage_apps.py`) | `uv run scripts/build_apps.py [--skip-client]` |
| `build_aibi.py` | Builds each bank's AI/BI dashboard (`dashboard.lvdash.json`) and Genie space (`genie.geniespace.json`) from its folder's `aibi/dashboard.yaml` and `genie.yaml`, its saved queries, profile, skin and `ask.py`; the files are committed and `resources/aibi.yml` deploys them; `--check` fails on a stale file (CAU-2183). Runs in the root project: it imports `bookdesk` | `uv run scripts/build_aibi.py [--check]` |
| `aibi_figures.py` | Every dashboard widget computed as the dashboard does and as the app does, from the same saved queries, on the warehouse (read-only) or DuckDB; one Markdown row per widget, exit 1 on a difference (CAU-2183) | `uv run scripts/aibi_figures.py --profile aibi-acc` or `--duckdb` |
| `genie_vs_ask.py` | After a deploy: CAU-2210's recorded questions through the app's Ask and Genie One on acc, as the profile's user, with the engine's comparison; per question the expected figure from DuckDB (a saved query reduced as `genie_vs_ask.yaml` says), whether each answer holds it, the time, the number guard, the catalog check and the mode (preamble or not); appends one run to `docs/research/genie-vs-ask.md` (CAU-2218). Runs in the root project: it imports `bookdesk` | `uv run scripts/genie_vs_ask.py --profile aibi-acc [--bank cauchy] [--no-preamble] [--deadline 300]` |
| `curated_answers.py` | The curated Ask answers (the bank's `ask.py`) from the local books, as Markdown: per question the summary, the SQL and the first rows, as Ask answers without a model; the artefact the data-integrity critic judged for CAU-2221 (`docs/stories/CAU-2221-answers.md`). Runs in the root project: it imports `bookdesk` | `uv run scripts/curated_answers.py [--rows 3]` |
| `aibi_genie_check.py` | After a deploy: each dashboard's published URL, and each Genie space asked its sample questions, every answer's tables inside the bank's schema (opens one Genie conversation per question) (CAU-2183) | `uv run scripts/aibi_genie_check.py --profile aibi-acc` |

`setup_acc.py` and `publish_data.py` are PEP 723 scripts (`# /// script` with `databricks-sdk`
pinned exact), so they need no root `pyproject.toml`; `uv run` resolves their dependencies.
`publish_data.py` also takes `bankgen` as a uv path source (`../src/bankgen`), so the table order and the
view SQL have one definition, and `duckdb` for the local counts. The key `setup_acc.py` needs is
read from the environment, else from `--env-file` (the repo's `.env` by default), and is never
printed. Pass the profile explicitly; never deploy from here.

The warehouse: `--warehouse` (id or name, on acc `_XXS_SQL_WAREHOUSE`), else `DATABRICKS_WAREHOUSE_ID`,
else the workspace's single serverless warehouse; the workspace and warehouse are recorded in
`memory-bank/ACTIVE-CONTEXT.md` (OA-002), not in the code.

Tests (unit, the `WorkspaceClient` mocked, no network) run in an ephemeral environment that takes
`bankgen` and its exact pins from `./src/bankgen`, plus pytest and the SDK; `uv run --project src/bankgen --with
databricks-sdk==...` does not expose the SDK on a fresh clone (uv 0.12.9, the same as CAU-2172 found
for mypy), so the command does not rely on it:

```sh
uv run --no-project --with pytest --with databricks-sdk==0.154.0 --with ./src/bankgen pytest scripts/tests -m unit
```

The dialect check (integration, by hand, after a publish): every query under `config/queries/` on
DuckDB and on the warehouse with the same parameters, per bank, plus the landing figures of
September 2026; `config/queries/README.md` holds the dialect table:

```sh
uv run --no-project --with pytest --with databricks-sdk==0.154.0 --with ./src/bankgen pytest scripts/tests/test_queries_dialect.py -m integration -s --profile aibi-acc --warehouse _XXS_SQL_WAREHOUSE
```

Lint and types, under `src/bankgen/pyproject.toml`'s settings (`scripts/ruff.toml` extends it; the
pre-commit mypy hook covers `scripts/*.py`, not the tests, as `src/bankgen/` and not `tests/bankgen/`; mypy runs
through `uvx` with the SDK added, since `uv run --project src/bankgen --with` does not expose the SDK to
mypy on a fresh clone):

```sh
uv run --project src/bankgen ruff check scripts && uv run --project src/bankgen ruff format --check scripts
uvx --from "mypy>=2.4,<3" --with databricks-sdk==0.154.0 --with duckdb==1.5.6 mypy --config-file src/bankgen/pyproject.toml --strict scripts/setup_acc.py scripts/publish_data.py
```
