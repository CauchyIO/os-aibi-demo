# Personal dashboards: the artefact, its storage and the sharing model

Design section of CAU-2161, 2026-10-19. It lives here until `docs/TECHNICAL-DESIGN.md` exists
(CAU-2157), which should take it over as its dashboards section. It rests on Victor's decisions of
2026-10-19 (the Linear project description; `memory-bank/SYSTEM-PATTERNS.md` § Decisions), on
`docs/research/claude-dashboards-and-frontend.md` § Claude dashboards and § Mapping, and on
`docs/research/lakebase.md` § 3 to § 5 and § Recommended design. The code is `src/bookdesk/dashboards/`
and `src/bookdesk/state/`; the three example specifications are `tests/fixtures/dashboards/`.

## Summary

1. A dashboard is a JSON specification (`src/bookdesk/dashboards/spec.py`, pydantic), rendered by the
   app's own components, one tile kind per component. Model-written HTML is out.
2. Each dashboard and each tile carries a `context` that is never rendered: how the figure is
   computed, from which columns, over which window, in which unit, which direction is better, how to
   read it, its caveats. The building agent writes it; the interpretation agent reads it. Targets and
   thresholds are optional and only ever given by the user; an OKR tile names its key result in
   `src/apps/<bank>/okr.yaml` instead of copying it.
3. The app's state sits behind one seam (`src/bookdesk/state/db.py`): DuckDB in dev, Postgres on
   Lakebase on acc, the same plain SQL and the same versioned migrations for both.
4. Seven tables hold the dashboards (below), next to the agents' `findings`; every row carries the
   bank (`profile`) and the owner's address (`owner_email`).
5. A dashboard is private until its owner shares it with named users of the same bank's app or with
   everyone in it; viewers read, only the owner writes. The check is in the app, because the app
   connects to Lakebase as its own service principal.
6. A refresh re-runs every tile's SQL as of the run's month and stores the results as one run; the
   last 30 runs per dashboard are kept, which is what report memory and comparison (CAU-2175) need.

## The specification

| Part | Holds | Rule |
|---|---|---|
| `spec_version` | `1` | Bumped only with a migration of the stored JSON |
| `profile` | The bank the dashboard was built in | Must be a bank `src/bookdesk/profiles.py` declares; the code names no bank |
| `title`, `question` | A message title; the user's question in their words | At most 140 and 500 characters |
| `tiles` | 1 to 12 tiles | Unique `tile_id` |
| `layout` | Rows of at most four tile ids | Every tile placed exactly once; KPI tiles share a row only with KPI tiles (a `KpiRow`) |
| `context` | `purpose`, `how_to_read`, `caveats` for the whole dashboard | Never rendered |
| `provenance` | `written_by` (agent or user), `author`, `built_at`, `model`, `question_reading` | `question_reading` is the agent's note on how it read the question |

A tile:

| Part | Holds | Rule |
|---|---|---|
| `chart` | `kpi`, `month_line`, `month_bars`, `month_area`, `category_bars`, `table` | `Kpi` in a `KpiRow`, `MonthLine`, `MonthBars`, `MonthArea` (parts of a whole over time), `CategoryBars` (horizontal), `RowsTable`; the chart rules of `memory-bank/SYSTEM-PATTERNS.md` § The app as built apply unchanged |
| `query_key` or `sql` | A saved query under `config/queries/` or one read-only SELECT | Exactly one; `sql` must pass the SQL guard (`src/bookdesk/model/guards.py`) when saved and again at every run |
| `parameters` | Values for the query's parameters | A string may hold `{as_of}` or `{as_of-N}`, the run's month or N months before it, as the OKR configuration does |
| `encoding` | `x`, `y`, `series` (month charts, category bars), `value` (KPI: the last row's column), `columns` (table) | Checked per chart kind |
| `format` | `unit` from the OKR vocabulary (`money`, `count`, `share`, `points`, `per_1000`, `bps`, `number`) plus `text` and `month`; `digits`; `column_units` for tables | Money in the bank's currency and locale through `src/ui/hooks/use-fmt.ts` |
| `max_rows` | Rows shown and stored | At most 200, the guard's cap |
| `provenance` | `written_by`, `author`, `written_at`, `query_keys` (the saved queries it reads or derives from), `built_as_of`, `guard_note` (the number guard's note when it rewrote the title) | A `query_key` tile names its query in `query_keys` |
| `context` | See below | Never rendered |

The tile `context` comes in one of two forms:

- **Written by the builder**: `computed` (the formula in words), `columns`, `window`, `unit` (in
  words), `direction` (`higher`, `lower`, `neither`), `how_to_read` are required; `caveats`,
  `targets` and `thresholds` are optional. `targets` and `thresholds` carry `given_by: "user"`, so
  the model cannot set a threshold on its own; `thresholds` is the OKR configuration's threshold
  rule (`on_track_at`, `breached_at`).
- **An OKR tile**: only `okr: {domain, key_result}`. The interpretation agent reads the formula,
  window, unit, direction, status rule, targets, caveats and `how_to_read` from the bank's OKR
  configuration (CAU-2153), so nothing is duplicated; any written field beside `okr` is refused.

`check_references` adds what the schema cannot see alone: every saved query exists, takes the
parameters given and receives those it has no default for, an ad-hoc SQL tile receives every
`:name` it uses, every OKR reference exists.
The stored form is `canonical_json` (sorted keys, no spaces); `spec_hash` is its SHA-256.

**The version rule.** A saved change to the specification is a new row in `dashboard_versions` with
the next number, and `dashboards.current_version` points to it; a save with the same `spec_hash` adds
nothing. Versions are never edited or deleted; restoring version *n* saves its specification again
as a new version. A run records the version it ran.

## Storage

| | Dev (the laptop) | Acc (Databricks) |
|---|---|---|
| Data | `data/out/<bank>.duckdb`, read-only | Delta in `book_desk_<bank>.<bank>`, the serverless warehouse |
| State | `data/out/app-state.duckdb`, both banks, `profile` column | Lakebase project `book-desk`, branch `production`, database `book_desk_<bank>` per app, schema `bookdesk` |
| Driver | `DuckDbStateDb`: a connection per session, so the API and the agents CLI take turns on the file | `PostgresStateDb`: psycopg 3, one connection under a lock, a fresh OAuth token at every reconnect |
| Identity | The developer (`DEVELOPER_EMAIL` in `.env`) | The app's service principal connects; the signed-in user's `X-Forwarded-Email` is the row's owner |

The state file is not inside a bank's data file, although the issue's wording allowed that:
`bankgen` deletes `<bank>.duckdb` on every regeneration, the query service opens it read-only, and
the Ask surface runs model-written SELECTs on that connection, which could then read other users'
dashboards and conversations. On acc the two are separate engines anyway.

The SQL is the subset both engines accept: `TEXT`, `INTEGER`, `BOOLEAN`, `CREATE TABLE IF NOT
EXISTS`, `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, `INSERT ... ON
CONFLICT (...) DO UPDATE`, `?` positional parameters (the Postgres driver turns them into psycopg's
`%s`). Ids are UUIDs made in the app; times are ISO 8601 UTC strings with milliseconds; JSON is
`TEXT`. Migrations are `src/bookdesk/state/migrations/NNNN_name.sql`, applied in order at startup in one
transaction each and recorded in `schema_migrations` (Databricks documents no migrations tool:
`docs/research/lakebase.md` § 5). Only the app migrates, because its principal owns the schema: the
migrations create schema `bookdesk` when it is missing (`ensure_schema`), and an ordinary connection
only sets the search path, so a reader role with `USAGE` and DML on the schema and no `CREATE` on the
database connects too. A job calls `require_migrated` and refuses an older schema.

**Choosing the driver.** `STATE_BACKEND=duckdb|postgres` when set; otherwise Postgres when `PGHOST`
is present (the app's `postgres` resource injects it), else DuckDB at `APP_STATE_DB`. On Databricks
the `postgres` resource injects `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGSSLMODE` and no
password; the app reads `LAKEBASE_ENDPOINT` (`value_from: postgres`, which resolves to the endpoint
path: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/environment-variables)
and mints the token with `w.postgres.generate_database_credential(endpoint=...)`. Without it, or
without `PGPASSWORD` for a plain Postgres, the app refuses to start: there is no fallback to DuckDB
on Databricks. `STATE_SCHEMA` overrides the schema name (tests). A `PGHOST` left in a developer's
`.env` switches the laptop to Postgres too; `STATE_BACKEND=duckdb` pins it back.

## Tables

Every table is created by the migrations in both engines; the driver that holds it is DuckDB in dev
and Postgres on Lakebase on acc, with no exception.

| Table | Key | Holds | Written by |
|---|---|---|---|
| `findings` | `finding_id` | The agents' findings (migration 0001, the pre-seam table adopted as it is); bank-wide, so no owner; `status` is the latest decision (OA-028) | The agents (app principal, job); a user's status change |
| `dashboards` | `dashboard_id` | `profile`, `owner_email`, `title`, `question`, `current_version`, `created_at`, `updated_at`, `archived_at` (delete as the user sees it) | The owner |
| `dashboard_versions` | `(dashboard_id, version)` | `profile`, `owner_email`, `spec_json`, `spec_hash`, `written_by` (agent or user), `note`, `created_at`; immutable | The owner (the agent on their behalf) |
| `dashboard_shares` | `(dashboard_id, grantee)` | `grantee` a lower-case address or `*` (everyone in this app), `profile`, `owner_email`, `created_at`; no row is private | The owner |
| `dashboard_schedules` | `dashboard_id` (one schedule per dashboard) | `frequency` (daily, weekly, monthly), `weekday` (ISO 1 to 7), `day_of_month` (1 to 28), `time_of_day`, `timezone` (IANA), `recipients_json`, `active`, `next_run_at` (UTC), `last_run_at`, `last_run_id`, `profile`, `owner_email` | The owner; the job updates the last and next run |
| `dashboard_runs` | `run_id` | `dashboard_id`, `version`, `profile`, `owner_email` (the dashboard's owner), `kind` (build, manual, schedule), `triggered_by` (the owner's address or `schedule`), `as_of`, `started_at`, `finished_at`, `status` (running, succeeded, partial, failed), `results_json` (per tile: rows, row count, truncated, or the error class), `error`, `latency_ms`, `interpretation`, `interpretation_authored_by`, `model`, `input_tokens`, `output_tokens`, `recipients_json`, `sent_at` | The refresh (owner or job); the job adds the interpretation and `sent_at` |
| `chat_messages` | `message_id`; unique `(conversation_id, seq)` | `profile`, `owner_email`, `dashboard_id` (optional), `role` (user, assistant, tool), `content_json`, `created_at` | The owner (the agent's replies on their behalf) |
| `schema_migrations` | `version` | `name`, `applied_at` | The app at startup |

Indexes: `findings (profile, detected_at)`, `dashboards (profile, owner_email)`,
`dashboard_shares (profile, grantee)`, `dashboard_runs (dashboard_id, started_at)`. None sits on a
column that an update changes, so DuckDB's limits on updating indexed columns never apply.

**Owner on every write.** A write takes the actor the caller names, or the signed-in user:
`acting_email()` (`src/bookdesk/state/actor.py`) returns `X-Forwarded-Email` in lower case; locally
`DEVELOPER_EMAIL` from `.env`; inside Databricks Apps a request without the header writes nothing.
`/api/whoami` reports the same address locally, so the address the client shows is the one rows carry.

## Sharing

- Private by default: no share row, only the owner sees the dashboard.
- Shared with named users of the same bank's app, or with everyone in it (`*`). There is no link
  sharing and no sharing across banks: each bank is its own app and its own database on acc, and
  every store method takes the bank and filters on `profile`, which matters in dev, where one API
  serves both banks over one state file. A dashboard id of another bank reads as absent.
- Viewers read the dashboard, its versions, its schedule and its runs. Only the owner saves a
  version, shares, schedules, refreshes, archives, or writes to the conversation. A dashboard a
  reader may not see reads as absent (`DashboardNotFoundError`), so its existence does not leak;
  a viewer's write is `NotOwnerError`.
- The check is in `DashboardStore`, not in Postgres: the app connects as its principal, and a
  Postgres role per user is not documented for apps (`docs/research/lakebase.md` § 3; OA-018).
- What a viewer sees is the owner's last run. "Refresh now" is the owner's, so rows the owner may
  read are never re-read and stored by someone with other grants.

## Refresh

`refresh_dashboard` (`src/bookdesk/dashboards/refresh.py`) is the one function behind "Refresh now"
(CAU-2163) and the scheduled job (CAU-2164):

1. Load the current version. The run's month is `run_as_of`: the last closed month before the run,
   capped at the bank's last data month (`window_to` in the bank's profile).
2. Start a `dashboard_runs` row (`running`), then run every tile through the `QueryService` seam
   (DuckDB in dev, the warehouse on acc, as the signed-in user when a token is forwarded, as the
   job's identity in a job), with its parameters resolved and the SQL guard applied again.
3. Store each tile's rows up to `max_rows` with the count and a truncation flag (an SQL tile runs
   one row past its cap, so its count then reads "more than `max_rows`", not the true total), or its error class
   and message; a failed tile does not stop the others. The run ends `succeeded`, `partial` or `failed`.
4. Delete the runs beyond the newest 30 of that dashboard.

The run records the version it loaded, so a save during the run cannot mislabel it. A process that
dies between the start and the end leaves a run in `running`; the job (CAU-2164) treats one older
than its own timeout as failed.

Opening a dashboard shows the last run; whether opening it should also re-run it stays OA-017.

## Limits

| Limit | Value | Where |
|---|---|---|
| Tiles per dashboard | 12 | `MAX_TILES` |
| Tiles per layout row | 4 | `MAX_TILES_PER_ROW` |
| Rows per tile, shown and stored | 200 | `MAX_ROWS_PER_TILE`, the SQL guard's `MAX_ROWS` |
| SQL per tile | 8,000 characters, one read-only SELECT | `MAX_SQL_CHARS`, `guard_sql` |
| Specification size | 256,000 bytes | `MAX_SPEC_BYTES` |
| Runs kept per dashboard | 30 | `KEEP_RUNS` |
| Recipients per schedule | 10 | `MAX_RECIPIENTS` |
| One build by the senior agent | 24 tool calls, 200,000 input tokens, 16,000 output tokens | `BUILD_BUDGET`, for CAU-2162 to enforce and show |

## What the next stories build on

| Story | Uses |
|---|---|
| CAU-2162 (the senior agent) | `DashboardSpec` as the structured output, `check_references` and the guard before it proposes, `BUILD_BUDGET`, `DashboardStore.create` / `save_version` with `written_by="agent"`, `add_message` / `conversation`, `refresh_dashboard(kind="build")` for the first run and `record_cost` for the build's model, tokens and latency |
| CAU-2163 (the pages) | `list_for`, `get`, `versions`, `share` / `shares`, `set_schedule` / `stop_schedule` / `schedule` with `ScheduleInput` and `next_run_at` (the form's next run), `refresh_dashboard(kind="manual")`, `runs`, `archive`, each with the request's bank as its first argument; `acting_email()` as the actor; `DashboardNotFoundError` as 404 and `NotOwnerError` as 403; a tile's `provenance.guard_note` for the rewritten-title note; never a route over the id-only job methods (`run`, `finish_run`, `record_*`, `mark_*`), which check no reader |
| CAU-2164 (the job) | `require_migrated`, `due_schedules(profile, now)`, `refresh_dashboard(kind="schedule")`, the tile `context` and, for an OKR tile, the bank's OKR configuration, `record_interpretation` (the text, model and tokens), `mark_sent` (True for exactly one caller), `mark_schedule_ran` |
| CAU-2175 (memory, time travel) | `dashboard_runs` already keeps every run's results, interpretation, model and tokens; no migration |

What CAU-2163 needs from a per-bank app folder (CAU-2158 splits the two banks into folders over one
engine, so none of this is a branch on a bank's name):

- The bank's profile, as `src/bookdesk/profiles.py` declares it today: its key (the rows' `profile`),
  currency and locale, and the last data month (`window_to`, for `run_as_of`). No time zone: Victor
  dropped it on 2026-10-20 (OA-071); the schedule form defaults to the bank's job zone (`okr.yaml`
  `report.timezone`, CAU-2163).
- Three suggested questions for the empty state (CAU-2163), as bank content, not code.
- The bank's OKR configuration (`src/apps/<bank>/okr.yaml`), which OKR tiles refer to.
- The app's own `postgres` resource bound to its database and `LAKEBASE_ENDPOINT` from it (acc), or
  the shared dev state file (dev).

## Configuration

| Variable | Where | Meaning |
|---|---|---|
| `DEVELOPER_EMAIL` | `.env` (dev only) | The owner of what the developer saves; ignored inside Databricks Apps |
| `STATE_BACKEND` | Optional | `duckdb` or `postgres`; otherwise Postgres when `PGHOST` is set |
| `APP_STATE_DB` | Optional, dev | The DuckDB state file, default `data/out/app-state.duckdb` |
| `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGSSLMODE` | Injected by the `postgres` app resource | The Lakebase connection |
| `LAKEBASE_ENDPOINT` | `value_from: postgres` in the app's config | The endpoint path the OAuth token is minted for |
| `PGPASSWORD` | A plain Postgres only | Instead of `LAKEBASE_ENDPOINT` |
| `STATE_SCHEMA` | Optional | The Postgres schema, default `bookdesk` |

## Open questions for Victor

1. State in its own DuckDB file next to the bank files (built), or inside each bank's data file as
   the issue's parenthesis reads? The second exposes the state to the Ask surface's SQL and is
   deleted by every data regeneration.
2. The job's Postgres identity (OA-024): run the job as the app's service principal (one role, no
   grants), or give the job principal its own role, which the app grants `USAGE` and DML on schema
   `bookdesk` at startup. CAU-2164's acceptance names "its own role"; the grant is that story's.
