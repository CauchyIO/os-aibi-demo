# Moving the app to Databricks

Superseded by `docs/TECHNICAL-DESIGN.md` § The bundle and the promotion pipeline; kept as the plan of its date, with the paths of that date.

The app runs locally against DuckDB so the content can be iterated without a warehouse. Every
Databricks dependency sits behind one seam, and the local side of each seam was built to the
shape AppKit expects, so migration is a swap, not a rewrite.

| Local | Databricks | Seam |
|---|---|---|
| `bookdesk/data/duckdb_query_service.py` over `data/out/<bank>.duckdb` | `bookdesk/data/warehouse_query_service.py`: the same saved queries on a serverless SQL warehouse through statement execution, as the user when the request carries the on-behalf-of token | `QueryService` protocol; same `config/queries/*.sql` files, same `:param` syntax and `-- @param` annotations |
| `client/src/hooks/use-analytics-query.ts` posting to `/api/analytics/query/:key` | `useAnalyticsQuery` from `@databricks/appkit-ui` | same name, signature and `{ data, loading, error }`; change one import |
| `@databricks/appkit-ui` components in data mode (`data={rows}`) | the same components | nothing to change; optionally switch to `queryKey` mode |
| `bookdesk/genie/model_genie.py` (curated list as the fallback) | the same module over the warehouse driver, or a Genie space | `GenieService` protocol; the Ask page already shows SQL, status and the disclaimer. The system prompt in `model_genie.py` is the draft of the Genie space instructions |
| `bookdesk/agents/scheduler.py` (in-process timer) | one job per agent, on the cron in `AgentDefinition.schedule`, running `python -m bookdesk.agents.cli --profile <bank>` or the agent's `ResponsesAgent.predict` | the registry is unchanged |
| `bookdesk/state/findings_store.py` (DuckDB file) | Lakebase (Postgres) with the same `findings` table, a second driver behind the `FindingsStore` protocol (CAU-2161) | plain SQL in one class |
| `bookdesk/agents/report.py` writing to `data/out/reports` | the same renderer writing to a Unity Catalog volume, delivered by email, Teams or a webhook from the job | nothing to change in the renderer |
| `x-bank-profile` header choosing the bank | one build (`VITE_BANK_PROFILE`) and one server pin (`BANK_PROFILE`) per bank | the header is a local convenience for one API serving both banks; a pinned server ignores it |
| `/api/whoami` from the OS user | the same route reading `X-Forwarded-Email` | already implemented |
| `ANTHROPIC_API_KEY` from `.env` | `ANTHROPIC_API_KEY_SECRET=book_desk_<bank>.secrets.anthropic_api_key`, read once as the app's service principal (`bookdesk/model/secrets.py`); `dbutils.secrets.get` in a job | `ModelService` seam; `MODEL_PROVIDER=none` in tests |

## Steps

1. **Data.** `uv run scripts/publish_data.py --profile <profile> --bank <bank> --warehouse <warehouse> --apply`
   (CAU-2160): uploads `data/out/<bank>/` to the volume `book_desk_<bank>.<bank>.raw`, creates one Delta table
   per Parquet table with `CREATE OR REPLACE TABLE ... AS SELECT * FROM read_files(...)` (`transactions/` is a
   directory of monthly parts), creates the three views from `data/src/bankgen/load.py`'s `VIEWS`, and checks
   every row count against the DuckDB file. The queries under `config/queries/` run unchanged on both engines
   (`config/queries/README.md`, the dialect table).
2. **Queries.** `node scripts/qualify-queries.mjs --catalog <catalog> --schema <schema> --out <dir>` writes the
   query files with fully qualified table names; copy them into the AppKit app's `config/queries/`.
   Or not: the publish script and the dialect check run the files as they are with the statement's default
   catalog and schema; CAU-2159 decides whether the app does the same, which would make this step unnecessary.
3. **Scaffold.** `databricks apps init --name <name> --features analytics,genie --set analytics.sql-warehouse.id=<id> --set genie.<key>=<space-id> --profile <profile>`
   per the `databricks-apps` skill, then replace the generated `client/src` with this repo's, keep
   `shared/`, and mount `server/agents` and `server/routes/agents.ts` as a custom plugin.
4. **Client.** Change the import in every page from `@/hooks/use-analytics-query` to `@databricks/appkit-ui/react`.
   Run `npm run typegen` and `databricks apps validate`.
5. **Genie.** Create one Genie space per bank over the tables, with the instructions in `docs/genie-instructions.md`
   (to be written from the curated questions), and point the `genie()` plugin at it.
6. **Agents.** One job per agent with the schedule from the registry, running the agents CLI against
   the warehouse through `WarehouseQueryService`, writing findings to Lakebase.
7. **Deploy.** `databricks apps deploy --profile <profile>`, stop the app between demos.

## What stays local only

The DuckDB files, the in-process scheduler, the curated question matcher, and the `data/` generator.
The dev state file admits one writing process at a time; the store opens it per operation so the API
and the agents CLI take turns.
