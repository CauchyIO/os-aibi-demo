# Lakebase for the Book Desk app state

Research note, 2026-10-19. Scope: what the current Databricks documentation and the `databricks` plugin
skills (0.2.20) say about Lakebase, so that agent findings, per-user dashboards and their schedules can
live in Postgres when the app runs on Azure Databricks, with DuckDB standing in locally. Nothing in the
repo was changed except the creation of this file. No workspace command was run.

## Summary

1. "Lakebase" today means **Lakebase Autoscaling** only: projects, branches, endpoints (computes), databases,
   roles. The older **Provisioned** tier (database instances, `CU_1`..`CU_8`) stopped being creatable on
   12 March 2026 and was upgraded in place by July 2026; its UI was retired on 1 September 2026.
2. It is **GA on Azure** (announced March 2026); Postgres 16/17/18, default 17; pgvector, pgcrypto,
   uuid-ossp, pg_trgm, postgis are all available with `CREATE EXTENSION`.
3. Pricing is per **CU-hour of active compute** (2 GB RAM per CU, 0.5 CU minimum) plus **storage GB-month**,
   plus history (instant restore) and snapshot storage; with scale-to-zero an idle demo costs storage only.
4. A Databricks App binds a database with the **`postgres` app resource** (key `postgres`, permission
   `CAN_CONNECT_AND_CREATE`); the platform injects `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGSSLMODE`,
   `PGAPPNAME`; there is **no `PGPASSWORD`**: the app mints a one-hour OAuth token per connection with
   `generate_database_credential` on the endpoint. AppKit's `lakebase()` plugin (and `@databricks/lakebase`,
   a `pg.Pool` wrapper) do the refresh.
5. The Postgres role is the **app's service principal** (role name = client ID). Per-user ("on-behalf-of")
   Postgres connections exist on the platform (`postgres` user API scope) but AppKit 0.88 marks the resource
   **app-only** in its current execution API; per-user rows must therefore be keyed in app code by the
   identity headers (`X-Forwarded-User`, `X-Forwarded-Email`), not by Postgres roles.
6. Bundles can create everything: `postgres_projects`, `postgres_branches`, `postgres_endpoints`,
   `postgres_roles`, `postgres_databases`, `postgres_catalogs`, `postgres_synced_tables` (documented as Beta);
   the legacy `database_instances` key still works but now creates Autoscaling projects.
7. A serverless Python job connects with the SDK (`w.postgres.generate_database_credential`) and psycopg,
   `sslmode=require`; the job identity needs its own Postgres role and grants, or the job runs as the app SP.
8. Databricks documents **no migrations tool**; the documented pattern is `CREATE ... IF NOT EXISTS` at
   startup, with Drizzle/Prisma mentioned only as ORMs. Plain versioned SQL run at startup fits both engines.
9. A laptop can reach the public endpoint with the user's own OAuth token (`sslmode=require`), as long as the
   workspace does not disable public network access; the trap is schema ownership (deploy first, so the SP
   owns the schema), not networking.
10. Reverse direction: registering the database as a **Unity Catalog catalog** makes every table queryable,
    read-only, from a serverless SQL warehouse (and therefore AI/BI) with no copy; Lakebase CDF (Public
    Preview) additionally lands change history as Delta tables.

## What we have today

- `server/agents/findings-store.ts`: one `findings` table in the DuckDB file `data/out/app-state.duckdb`
  (`APP_STATE_DB` in `server/config.ts`), opened with `@duckdb/node-api`. DDL is `CREATE TABLE IF NOT
  EXISTS` plus an `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` list standing in for migrations. Columns are all
  `VARCHAR`; JSON payloads (`evidence_json`, `rows_json`, `query_keys_json`) are serialised strings.
  Parameters are DuckDB named parameters (`$id`, `$profile`, ...), which Postgres does not accept.
- Decisions on findings are a `status` column on the same row (`setStatus`); there is no per-user table and
  no notion of "who decided".
- `memory-bank/SYSTEM-PATTERNS.md` and `docs/migration.md` already record the decision: "Findings:
  `server/agents/findings-store.ts`, DuckDB file locally; Lakebase, same table, on Databricks", and the
  agents become "one Lakeflow job per agent".
- `/api/whoami` reads the OS user locally and `x-forwarded-email` when deployed.
- `package.json` carries `@databricks/appkit-ui` 0.88 but not `@databricks/appkit`; the Express server is
  the repo's own, not an AppKit `createApp()` yet. `pg` is not installed.
- No `app.yaml` or `databricks.yml` exists yet; the scaffold is still ahead of us.

## What the docs say now

### 1. Product names, generations, Azure status, pricing, minimum capacity

**Generations.** The skill is categorical:

> "Provisioned Lakebase no longer exists — never create it. The old Provisioned tier (static, non-scalable
> Postgres; `databricks database` CLI / `w.database` SDK) is being migrated to Autoscaling over summer 2026,
> with no customer action required. Lakebase today is Autoscaling-only (`databricks postgres` /
> `w.postgres`)."
> (`databricks-lakebase/SKILL.md`)

The docs confirm the timeline (https://docs.databricks.com/aws/en/oltp/upgrade-to-autoscaling):

> "Since March 12, 2026, new Lakebase instances are created as Autoscaling projects, not Provisioned
> instances." ... "The upgrade of Lakebase Provisioned instances to Autoscaling completed in July 2026."
> ... "The Provisioned UI remains available until September 1, 2026" ... "The upgrade is automatic.
> Connections restart briefly during the transition."

Names in use: "Lakebase Postgres" / "Lakebase Autoscaling" (current) and "Lakebase Provisioned" (retired).
The CLI group is `databricks postgres`; the SDK module is `w.postgres`; the REST prefix is
`/api/2.0/postgres/`. No rename beyond that in 2026.

Release-note timeline (https://docs.databricks.com/aws/en/release-notes/lakebase/):

> 22 Jan 2026 "Lakebase is now generally available." / 2 Mar 2026 "Lakebase now includes high
> availability." / 12 Mar 2026 "New Lakebase instances include autoscaling by default" / 16 Mar 2026 "You can
> now add Lakebase databases as resources for your Databricks app." / 12 May 2026 "Lakebase Change Data Feed
> (CDF) is now in Public Preview" / 13 May 2026 "New Lakebase instances now scale to zero by default after 24
> hours of inactivity" / 1 Jun 2026 "Starting June 1, 2026, snapshot storage is billable for Lakebase." /
> 18 Jun 2026 "Lakebase now supports Postgres 18." / 14 Aug 2026 "Lakebase Postgres APIs are now generally
> available" / 18 Sep 2026 "Lakebase Search is now generally available."

**Azure.** The Azure landing page (https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/,
updated 2026-10-12) carries no preview label: "Lakebase is a fully managed Postgres database integrated
into the Databricks platform." Microsoft's Azure update AZ557991 (2 March 2026) announced "the General
Availability of Azure Databricks Lakebase". The skill: "available on both AWS and Azure (GA)". Only
Lakebase CDF is marked "(Public Preview)" on the Azure page. Projects are created in the workspace region
("Your Lakebase project is created in your Databricks workspace region",
https://docs.databricks.com/aws/en/oltp/projects/manage-projects); the Azure regional Postgres hostname
pattern is `*.database.<region>.azuredatabricks.net`
(https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/private-link).

**Pricing model (one line).** Active compute per CU-hour (each CU is ~2 GB RAM), storage per GB-month,
plus history (instant-restore) storage and, since June 2026, snapshot storage; nothing for compute while
scaled to zero ("You pay only for active compute time, not for idle periods",
https://docs.databricks.com/aws/en/oltp/projects/scale-to-zero). The public price list at
https://www.databricks.com/product/pricing/lakebase renders client-side and could not be read here; a search
summary of the former docs pricing page quoted indicative AWS US-East figures ($0.111 per CU-hour, $0.35
per GB-month storage, $0.20 per GB-month instant-restore storage, $0.09 per GB-month snapshot storage).
Treat those as unverified for Azure; `system.billing.list_prices` on the workspace is the authority.

**Minimum capacity for a demo.** Autoscale range 0.5–32 CU, "Max − Min <= 16 CU"; 0.5 CU is ~1 GB RAM
and 104 direct connections, 1 CU is 209 (`references/computes-and-scaling.md`). The docs' own defaults
disagree with each other ("8–16 CU" for the project-creation compute versus "2↔4 CU" under compute
defaults on https://docs.databricks.com/aws/en/oltp/projects/manage-projects; the CLI `create-project`
in the skill yields "1 CU min/max, scale-to-zero"), so set the range explicitly: **0.5–2 CU, scale-to-zero
on**. Wake-up is "within a few hundred milliseconds" (scale-to-zero page), though the Apps template page
warns "the first query after a long pause might take a few seconds to respond"
(https://docs.databricks.com/aws/en/oltp/projects/databricks-apps).

### 2. Provisioning: bundle resources, CLI, create-and-tear-down

Bundle resource keys on https://docs.databricks.com/aws/en/dev-tools/bundles/resources (all marked Beta
in the docs): `postgres_project`, `postgres_branch`, `postgres_endpoint`, `postgres_database`,
`postgres_role`, `postgres_catalog`, `postgres_synced_table`, `postgres_snapshot_schedule` (direct
deployment engine only). Legacy keys `database_instance`, `database_catalog`, `synced_database_table`
remain, with the note: "New database instances created by the `database_instances` resource are now created
as Lakebase Autoscaling projects... For new Lakebase work, we recommend using the `postgres_projects`
resource instead." The skill (0.2.20) still says DAB `postgres_synced_tables` "is not yet available"; the
docs page now documents it with an example, so the skill is behind the docs on that point.

Minimal YAML assembled from the docs' examples (the `production` branch and its `primary` endpoint are
auto-created with the project; `postgres_databases.role` is "Required on create", hence the explicit owner
role):

```yaml
resources:
  postgres_projects:
    bookdesk:
      project_id: bookdesk-${bundle.target}
      display_name: "Book Desk app state (${bundle.target})"
      pg_version: 17
      history_retention_duration: "604800s"      # 7 days of instant restore
  postgres_endpoints:
    primary:
      parent: ${resources.postgres_projects.bookdesk.id}/branches/production
      endpoint_id: primary
      endpoint_type: ENDPOINT_TYPE_READ_WRITE
      autoscaling_limit_min_cu: 0.5
      autoscaling_limit_max_cu: 2
  postgres_roles:
    owner:
      parent: ${resources.postgres_projects.bookdesk.id}/branches/production
      role_id: app-owner
      postgres_role: app_owner
  postgres_databases:
    state:
      parent: ${resources.postgres_projects.bookdesk.id}/branches/production
      database_id: bookdesk-state
      postgres_database: bookdesk_state
      role: ${resources.postgres_roles.owner.id}
  apps:
    bookdesk_cauchy:
      name: bookdesk-cauchy
      source_code_path: .
      resources:
        - name: postgres
          postgres:
            branch: ${resources.postgres_projects.bookdesk.id}/branches/production
            database: ${resources.postgres_databases.state.id}
            permission: CAN_CONNECT_AND_CREATE
```

Whether `postgres_endpoints` may re-declare the auto-created `primary` endpoint or must create a second
one is not stated in the docs; the alternative is to drop that block and resize the auto-created endpoint
with `databricks postgres update-endpoint ... "spec.autoscaling_limit_min_cu,spec.autoscaling_limit_max_cu"`.
Verify with `databricks bundle validate` before relying on it.

CLI equivalents (`databricks-lakebase/SKILL.md`; always `--profile <PROFILE>`):

```bash
databricks postgres create-project <PROJECT_ID> --json '{"spec": {"display_name": "<NAME>"}}'
databricks postgres list-branches projects/<PROJECT_ID>
databricks postgres list-endpoints projects/<PROJECT_ID>/branches/production   # status.hosts.host, name
databricks postgres list-databases projects/<PROJECT_ID>/branches/production   # status.postgres_database
databricks postgres create-endpoint ... --json '{"spec": {"endpoint_type": "ENDPOINT_TYPE_READ_WRITE", "autoscaling_limit_min_cu": 0.5, "autoscaling_limit_max_cu": 4.0}}'
databricks postgres delete-project projects/<PROJECT_ID>            # soft delete; --purge is permanent
```

Tear-down: `bundle destroy` or `delete-project`. "Soft-deleted projects are retained for 7 days" and
"deleted project IDs are reserved for 7 days" (manage-projects), so a destroy-and-recreate under the same
`project_id` within a week fails unless `--purge` was used. Branches are the cheaper disposable unit:
copy-on-write, with a required expiry policy (`"ttl": "172800s"` suggested for demos, `no_expiry` for
permanent), "10 unarchived branches per project" (skill) / "500 branches per project" (docs). Project
creation is a long-running operation; the CLI waits by default.

### 3. Binding to a Databricks App

Resource type and key (https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/lakebase):

> "The default key is `postgres` for Lakebase Autoscaling and `database` for Lakebase Provisioned." ...
> "Currently, the only available permission is **Can connect and create**." ... "You must have `CAN MANAGE`
> permission on the Lakebase project to add it as an app resource." ... "Azure Databricks creates a
> PostgreSQL role in the selected database. The role name matches the service principal's client ID. If
> the role already exists, Azure Databricks reuses it." ... "Azure Databricks grants the service principal
> `CONNECT` and `CREATE` privileges on the selected database." ... "Do not change a `database` resource to
> `postgres` in an existing app configuration. The `database` and `postgres` resource types create separate
> Postgres roles."

Injected variables, same page: `PGAPPNAME` (app name), `PGDATABASE`, `PGHOST`, `PGPORT`, `PGSSLMODE`,
`PGUSER` ("Service principal's client ID and role name"). They "reflect the first" database resource only.
There is no `PGPASSWORD` for Autoscaling; the `databricks-apps-python/references/5-lakebase.md` reference
that lists `PGPASSWORD` and "Public Preview" describes the retired Provisioned era and should not be
followed. `LAKEBASE_ENDPOINT` is not auto-injected; AppKit asks for it in `app.yaml`:

```yaml
env:
  - name: LAKEBASE_ENDPOINT
    valueFrom: postgres
```

Token (https://docs.databricks.com/aws/en/oltp/projects/authentication):

> "OAuth tokens expire after one hour." ... "Token expiration is enforced only at login. Open connections
> remain active even after the token expires." ... "Check the expiration time of the OAuth token on each use
> and refresh when needed." ... "OAuth tokens are workspace-scoped and must belong to the same workspace that
> owns the project." ... "The built-in PgBouncer connection pooler does not support OAuth authentication."

The call is `w.postgres.generate_database_credential(endpoint="projects/{p}/branches/{b}/endpoints/{e}")`,
returning `token` and `expire_time`; the CLI equivalent is `databricks postgres
generate-database-credential <endpoint path>`. The skill adds: "Tokens expire after 1 hour; implement
refresh", "24h idle timeout is guaranteed", "Always use `sslmode=require`".

For Node, the documented path is AppKit's plugin or the standalone package rather than hand-rolled `pg`
(the node-postgres pool page does not document a password-as-function option, so do not rely on it):

> "Provides a PostgreSQL connection pool for Databricks Lakebase Autoscaling with automatic OAuth token
> refresh." ... "Standard `pg.Pool` compatible with any PostgreSQL library or ORM" ... "Automatic OAuth
> token refresh (1-hour tokens, 2-minute refresh buffer)"
> (`npx @databricks/appkit docs ./docs/plugins/lakebase.md`, AppKit 0.88.1)

```ts
import { createApp, lakebase, server } from "@databricks/appkit";
const AppKit = await createApp({ plugins: [server(), lakebase()] });
await AppKit.lakebase.query("SELECT * FROM app.orders WHERE user_id = $1", [userId]);
const pool = AppKit.lakebase.pool;            // raw pg.Pool
```

`@databricks/lakebase` 0.6.0 (depends on `pg` 8.18.0) is the same pool without AppKit:
`createLakebasePool({ host, database, endpoint, user, max })`, reading `PGHOST`, `PGDATABASE`,
`LAKEBASE_ENDPOINT`, `PGUSER`/`DATABRICKS_CLIENT_ID`, `PGPORT`, `PGSSLMODE`; username resolution is
"explicit config → `PGUSER` → `DATABRICKS_CLIENT_ID` → API lookup". It authenticates through the SDK's
default chain (`DATABRICKS_CLIENT_ID`/`SECRET` in the app, a CLI profile or `DATABRICKS_TOKEN` locally).

**Which identity is the Postgres role.** The service principal. The AppKit plugin doc is explicit about
on-behalf-of:

> "Lakebase is app-only through the new `appkit.asUser` and `runInCallerContext` APIs. Operations in those
> scopes fail with a clear error ... `Resource "postgres" is app-only in this version of AppKit and does
> not support OBO (on-behalf-of-user) execution. It runs as the service principal.`" ... "The platform has
> a `postgres` user API scope, but AppKit does not enable that capability in the new v1 execution API. For
> backward compatibility, deprecated `plugin.asUser(req)` and `runInUserContext` retain the existing
> per-user pool routing".

The platform side agrees that `postgres` is one of the user authorization scopes
(https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth lists `ai-functions`, `ai-gateway`,
`apps`, `files`, `genie`, `model-serving`, `postgres`, `sql`, `vector-search`, `sql:restricted-query`),
and a per-user connection would need a Postgres role per user ("Your Databricks identity must have a
corresponding Postgres role", authentication page). The identity the app sees comes from the proxy
headers (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/http-headers): `X-Forwarded-User`
"The user identifier provided by the IdP", `X-Forwarded-Email` "The user email provided by the IdP",
`X-Forwarded-Preferred-Username` "The user name provided by the IdP"; "These headers are only available
when the app runs inside Databricks Apps." AppKit's execution-context doc adds the trust rule: "Only trust
these headers behind the authenticated Apps proxy or your own trusted authentication boundary." The
AppKit Lakebase guide itself keys chat history by `req.header("x-forwarded-email")`.

**Roles and grants for the SP.** `CAN_CONNECT_AND_CREATE` means the SP "can create new objects but cannot
access existing schemas" (skill), so the SP must create and own its schema:

> "ALWAYS deploy the app before running it locally. This is the #1 source of Lakebase permission errors."
> ... "If you run `npm run dev` first, your credentials own the schema and the deployed app hits
> `permission denied`." (skill; AppKit lakebase doc)

To let other identities in (a developer, a job SP), the owner runs
(https://docs.databricks.com/aws/en/oltp/projects/postgres-roles and
https://docs.databricks.com/aws/en/oltp/projects/manage-roles-permissions):

```sql
CREATE EXTENSION IF NOT EXISTS databricks_auth;
SELECT databricks_create_role('8c01cfb1-62c9-4a09-88a8-e195f4b01b08', 'SERVICE_PRINCIPAL');  -- LOGIN only
SELECT databricks_create_role('victor@cauchy.io', 'USER');
GRANT USAGE ON SCHEMA bookdesk TO "8c01cfb1-62c9-4a09-88a8-e195f4b01b08";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA bookdesk TO "8c01cfb1-...";
ALTER DEFAULT PRIVILEGES IN SCHEMA bookdesk GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "8c01cfb1-...";
```

or via CLI: `databricks postgres create-role projects/<p>/branches/<b> --json '{"spec": {"identity_type":
"SERVICE_PRINCIPAL", "postgres_role": "<client-id>"}}'`. `databricks_superuser` ("inherits from
`pg_read_all_data`, `pg_write_all_data`, and `pg_monitor`", has `BYPASSRLS`) is for humans: "This role
should not be used in automated applications."

### 4. From a serverless Python job

Documented pattern (authentication page; `references/connectivity.md` Pattern 1 and 2):

```python
from databricks.sdk import WorkspaceClient
import psycopg

w = WorkspaceClient()  # job identity, no credentials in code
endpoint = w.postgres.get_endpoint(name="projects/<p>/branches/production/endpoints/primary")
cred = w.postgres.generate_database_credential(endpoint=endpoint.name)  # .token, .expire_time
conn = psycopg.connect(
    host=endpoint.status.hosts.host,
    dbname="bookdesk_state",
    user=w.current_user.me().user_name,  # email, or SP application ID
    password=cred.token,
    sslmode="require",
)
```

For long runs: SQLAlchemy `creator`/`do_connect` injecting the current token, "refresh within 2 minutes of
expiry" or "every 30-40 minutes", `pool_pre_ping=True`. Requirements: `databricks-sdk >= 0.81.0` for
`w.postgres`, psycopg 2 or 3 (not preinstalled; declare it in the job's serverless environment). The
Private Link page states that workloads "connecting from within the Azure Databricks workspace, such as
Azure Databricks Apps or Feature Store connectors, don't require" the Postgres Private Link endpoint;
serverless jobs are in the same position. The job's identity (the run-as user or SP) must have a Postgres
role and grants on the app schema (section 3), or the job must run as the app's SP.

### 5. Schema management and extensions

No Databricks page documents a migrations tool. The AppKit template "check[s] if tables exist on startup
and skip[s] creation if they do"; the Lakebase guide puts `CREATE SCHEMA IF NOT EXISTS` and `CREATE TABLE
IF NOT EXISTS` inside `onPluginsReady`. Drizzle and Prisma appear only as ORM clients over the pool
(`appkit.lakebase.pool`, `getOrmConfig()`); the skill's off-platform reference shows
`drizzle-orm/node-postgres/migrator` as community practice. The framework-examples page mentions none of
Prisma Migrate, Drizzle or Alembic. The connection-pooling page is relevant: "Use a direct connection for
`pg_dump`, schema migrations, and other tools that rely on session-level state" (and the pooler is
password-only anyway). AppKit's beta `database()` plugin generates CRUD from a `config/database/schema.ts`
but "does not support OBO and does not apply per-user or per-row authorization" and enforces a 30 s
`statement_timeout`; it is not needed here.

Extensions (https://docs.databricks.com/aws/en/oltp/projects/extensions): "Unless otherwise noted,
supported extensions can be installed using CREATE EXTENSION syntax." Available on PG 16/17/18 include
`vector` 0.8.x (pgvector), `pgcrypto` 1.3/1.4, `uuid-ossp` 1.1, `pg_trgm`, `pg_stat_statements`, `postgis`,
`hstore`, `citext`, `ltree`, `pg_jsonschema`, `databricks_auth`. Whether the app SP may run
`CREATE EXTENSION` is not stated; the skill's pgvector reference catches SQLSTATE `42501` and continues.
`gen_random_uuid()` is core Postgres since 13 and needs no extension.

### 6. Local parity: laptop to Lakebase

Possible, and documented for `psql`: "use a time-limited OAuth token as the password", "expires one hour
after it's generated", `psql "host=<HOST> user=<email> dbname=... sslmode=require"` with
`PGPASSWORD=$(databricks postgres generate-database-credential <endpoint> -o json | jq -r .token)`
(connect-psql page; skill). The project creator already has a role; others need `databricks_create_role`
or `create-role` with `"identity_type": "USER"`. `@databricks/lakebase` and AppKit's dev mode resolve the
user from the CLI profile (`DATABRICKS_CONFIG_PROFILE`) or `DATABRICKS_TOKEN`.

Network on Azure: the Postgres endpoint is public by default on port 5432, `sslmode=require`; "If you
have a client-side firewall, add the IP address used by Lakebase to your allowlist" (connection-strings).
Private Link for Lakebase is a separate "Inbound Private Link for performance-intensive services" endpoint,
"required in one case: when your applications connect to Lakebase from outside the Azure Databricks
workspace" with a regional connection string, and only if the workspace enforces private access
(public and private access are independent; private-only means "Allow Public Network Access" disabled on
the workspace). No page states that workspace IP access lists apply to Postgres connections. The real
constraint for parity is ownership: a schema created from the laptop belongs to the developer, not the SP.

### 7. Synced tables and the reverse direction

UC → Postgres, "synced tables" ("Previously known as Reverse ETL"): modes `SNAPSHOT`, `TRIGGERED`,
`CONTINUOUS` (the last two need Change Data Feed on the source); created with `databricks postgres
create-synced-table <catalog>.<schema>.<table> --json ...` or the `postgres_synced_tables` bundle resource;
"Each synced table uses up to 16 connections"; "Each source table can only be used to create 20 synced
tables"; read-only in Postgres ("Only SELECT queries, CREATE INDEX, and DROP TABLE are allowed"); owned by
`databricks_writer_<dbid>`, so the app SP needs a `GRANT SELECT`. Not needed for this app's analytics,
which stay on the warehouse.

Postgres → UC, two routes:

- **Register the database in Unity Catalog** (https://docs.databricks.com/aws/en/oltp/projects/register-uc):
  "creates a read-only catalog that represents your Postgres database"; "Query registered Lakebase
  databases from a serverless SQL warehouse or from notebooks and jobs running on serverless compute";
  "Catalogs registered from Lakebase databases are read-only"; "Each Unity Catalog catalog represents one
  Lakebase database"; requires `CREATE CATALOG` on the metastore. Created with `databricks postgres
  create-catalog <NAME> --json '{"spec": {"postgres_database": "bookdesk_state", "branch":
  "projects/<p>/branches/production"}}'` or the `postgres_catalogs` bundle resource. Queries hit the
  Postgres compute (and wake it).
- **Lakebase CDF** (https://docs.databricks.com/aws/en/oltp/projects/lakebase-cdf, Public Preview): each
  change "stored as a new row in a Unity Catalog managed Delta table" named `lb_<table_name>_history`,
  "batched and flushed every ~15 seconds"; needs `REPLICA IDENTITY FULL`, Postgres 17, tables in the
  `databricks_postgres` database (skill), a workspace-admin preview toggle, and no default-storage catalog.

### 8. Limits, backup, HA

- Connections: 104 at 0.5 CU, 209 at 1 CU, 839 at 4 CU, 1,678 at 8 CU, 3,357 at 16 CU, 4,000 cap
  (computes-and-scaling.md; connection-pooling page confirms 8 CU → 1,678); "Lakebase Postgres supports up
  to 1,000 concurrent connections" per instance on the sync-tables page; the PgBouncer pooler
  (`<endpoint-id>-pooler...`, transaction mode, "up to 10,000 concurrent client connections") "requires
  native Postgres password authentication". Idle connections close after 24 h; `statement_timeout` is
  not documented at the project level.
- Size: "8 TB logical data per branch" (skill); docs say storage per branch is "Adjustable on request".
  Per workspace: 1,000 projects; per project 500 branches, 3 root branches, 1 protected branch; per
  branch 500 roles, 500 databases, 6 read replicas; 20 concurrently active computes; 10 manual snapshots.
- Backup and restore: instant restore "creates a new root branch with your data as it existed at the
  selected moment"; "You can configure the restore window from 2 days up to 30 days, with a default of 7
  days"; the original branch is untouched, so "update your application connection configuration to point
  to the new branch". Snapshot schedules exist on root branches (`postgres_snapshot_schedule`), billable
  since June 2026. No `pg_dump` service; use it yourself over a direct connection. No cross-region DR
  statement was found.
- HA: "1 primary + 1–3 secondary compute instances across availability zones. GA on AWS and Azure";
  "Scale to zero must be disabled"; failover keeps committed transactions, terminates connections,
  `{endpoint-id}-ro...` serves readable secondaries. Not worth its cost for a demo.

## Recommended design for this repo

**Storage seam.** Replace the DuckDB-specific `FindingsStore` with one `StateStore` built over a two-method
driver interface, `run(sql, params: unknown[])` and `all<T>(sql, params: unknown[])`, with a DuckDB
implementation (`@duckdb/node-api`, positional `$1..$n`, which DuckDB accepts) and a Postgres implementation
(`@databricks/lakebase` or AppKit's `lakebase().pool`, same `$1..$n`). Keep the SQL in the common subset
both accept: `TEXT`, `BOOLEAN`, `INTEGER`, `TIMESTAMPTZ`, `CREATE TABLE IF NOT EXISTS`,
`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, `INSERT ... ON CONFLICT (pk) DO UPDATE`, no `SERIAL` (ids are
`crypto.randomUUID()` in the app, so no extension is needed), JSON as `TEXT` (promote to `JSONB` only if a
Postgres-only index is ever needed). Select the engine with `STATE_BACKEND=duckdb|postgres` in
`server/config.ts`; default `duckdb` locally, `postgres` in `app.yaml`. A laptop can run the Postgres path
against a `dev` branch (TTL 48 h) to prove it before deploying.

**Schema.** One Postgres schema `bookdesk`, created by the app SP at startup (deploy-first). Locally the
DuckDB file has no schema prefix, so the driver applies a `schema` prefix setting ("" for DuckDB).

| Table | Key | Columns (beyond the key) | Notes |
|---|---|---|---|
| `findings` | `finding_id` | as today, plus `profile` kept as the bank key | unchanged contract |
| `finding_decisions` | `(finding_id, decided_by_user_id)` | `decision`, `note`, `decided_at`, `decided_by_email` | replaces mutating `status` with an audit row; `status` on `findings` becomes the latest decision |
| `dashboards` | `dashboard_id` | `profile`, `owner_user_id`, `owner_email`, `title`, `spec_json`, `schedule_cron`, `timezone`, `created_at`, `updated_at`, `archived_at` | `spec_json` is the dashboard definition the renderer turns into HTML |
| `dashboard_runs` | `run_id` | `dashboard_id`, `ran_at`, `status`, `html_path`, `summary_text`, `summary_authored_by`, `error` | one row per scheduled or manual refresh; HTML on the volume, path here |
| `schema_migrations` | `version` | `applied_at` | plain SQL files under `server/state/migrations/NNN_*.sql`, applied in order by either engine at startup |

Indexes: `dashboards (profile, owner_user_id)`, `dashboard_runs (dashboard_id, ran_at DESC)`,
`findings (profile, detected_at DESC)`, `finding_decisions (finding_id)`.

**Keys and identity.** `owner_user_id` = `X-Forwarded-User` (the IdP's stable identifier), `owner_email` =
`X-Forwarded-Email` for display and for the agents' digest; locally both come from the OS user as
`/api/whoami` does today. Every per-user route filters on `owner_user_id` server-side; the database does
not enforce isolation because the app connects as its SP. Document this in SYSTEM-PATTERNS § Decisions as
"app-enforced per-user isolation; Postgres RLS deferred until AppKit re-enables OBO for `postgres`".
Per-bank separation stays a `profile` column inside one database (one app per bank already pins
`BANK_PROFILE`); a schema per bank is the alternative if the audience asks for hard separation.

**Roles.** Three identities touch the database: the app SP (schema owner, `CAN_CONNECT_AND_CREATE` from
the app resource), the daily job, and developers. Simplest: run the daily job **as the app's SP**
(`run_as: service_principal_name` in the job bundle), so there is one Postgres role and no grants to
maintain. If the job must run as another principal, the app grants at startup (it owns the schema):
`databricks_create_role('<job-sp-app-id>', 'SERVICE_PRINCIPAL')`, `GRANT USAGE`, `GRANT SELECT, INSERT,
UPDATE, DELETE ON ALL TABLES`, `ALTER DEFAULT PRIVILEGES`, idempotently. Developers get a `USER` role with
`databricks_superuser` for DML on the SP-owned schema (never DDL, which is why deploy comes first).

**Provisioning.** One `postgres_projects` resource per target in `databricks.yml` (section 2 YAML), Postgres
17, 0.5–2 CU, scale-to-zero on with a short timeout for `dev` and the default 24 h for the demo target,
history 7 days, no HA. Register the database as UC catalog `bookdesk_state` (`postgres_catalogs`) so the
findings and dashboard runs can be shown from a SQL warehouse and an AI/BI page without a copy; add CDF
only if change history becomes part of the story.

**Connection handling.** Direct endpoint (not the pooler, which is password-only); `max` 5 in the app;
`pool_pre_ping`-style retry on the first query after scale-to-zero; AppKit's host-versus-endpoint check
means `PGHOST` and `LAKEBASE_ENDPOINT` must describe the same branch.

## Open questions for Victor

1. Should the app server become an AppKit `createApp()` (so `lakebase()` and the analytics plugin come
   for free) at migration time, or stay the repo's own Express with `@databricks/lakebase`? The seam
   above works either way; the first is the platform's default and the second is less churn now.

    Victor, 2026-10-19: neither; the server becomes FastAPI (CAU-2165), so the seam is Python over the same two engines.

2. Is app-enforced per-user isolation acceptable for the demo, given AppKit 0.88 has made Lakebase
   app-only in its new execution API? The alternative (deprecated `plugin.asUser(req)`, one Postgres role
   per demo user, RLS policies on `current_user`) is more to set up and may disappear.

    Open action: OA-018 (on-behalf-of scope).

3. One database with a `profile` column, or one schema per bank? The former matches the current store; the
   latter is a stronger story for "findings stay per bank".

    Open action: OA-026 (Lakebase layout per bank).

4. Does the daily job run as the app's service principal (one role, no grants), or as a separate job SP?

    Open action: OA-024 (`run_as` and the Postgres role).

5. Confirm the Azure list price per CU-hour from the workspace's `system.billing.list_prices` before the
   cost line goes into the demo script; the public pricing page could not be read programmatically.

    Open action: OA-027 (Lakebase sizing for the demo).

6. Scale-to-zero timeout on demo day: keep the default 24 h (compute warm after the rehearsal) or set the
   demo script to open the Findings page a minute early, as it already does for the warehouse.

    Open action: OA-027 (Lakebase sizing for the demo).

7. Should finding decisions stay a `status` column (minimal change) or become the `finding_decisions`
   audit table proposed above?

    Open action: OA-028 (finding decisions).

## Sources

Skills (local, plugin `databricks` 0.2.20):
- `/Users/victorkuznetsov/.claude/plugins/cache/claude-plugins-official/databricks/0.2.20/skills/databricks-lakebase/SKILL.md`
  and `references/{connectivity,computes-and-scaling,synced-tables,lakehouse-sync,off-platform,pgvector}.md`
- `.../skills/databricks-apps/references/appkit/lakebase.md`, `.../references/platform-guide.md`
- `.../skills/databricks-apps-python/references/5-lakebase.md` (stale: Provisioned-era `PGPASSWORD`, "Public Preview")
- `.../skills/databricks-dabs/` (no Lakebase resource coverage)

AppKit, read with `npx @databricks/appkit docs` (0.88.1): `./docs/plugins/lakebase.md`,
`./docs/plugins/database.md`, `./docs/plugins/execution-context.md`; `npm view @databricks/lakebase` (0.6.0, `pg` 8.18.0).

Databricks documentation:
- https://docs.databricks.com/aws/en/oltp/projects and https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/
- https://docs.databricks.com/aws/en/oltp/upgrade-to-autoscaling
- https://docs.databricks.com/aws/en/release-notes/lakebase/
- https://docs.databricks.com/aws/en/oltp/projects/manage-projects
- https://docs.databricks.com/aws/en/oltp/projects/scale-to-zero
- https://docs.databricks.com/aws/en/oltp/projects/authentication
- https://docs.databricks.com/aws/en/oltp/projects/postgres-roles
- https://docs.databricks.com/aws/en/oltp/projects/manage-roles-permissions
- https://docs.databricks.com/aws/en/oltp/projects/connect, .../connection-strings, .../connection-pooling, .../connect-psql, .../framework-examples, .../build-applications
- https://docs.databricks.com/aws/en/oltp/projects/extensions
- https://docs.databricks.com/aws/en/oltp/projects/register-uc
- https://docs.databricks.com/aws/en/oltp/projects/sync-tables
- https://docs.databricks.com/aws/en/oltp/projects/lakebase-cdf
- https://docs.databricks.com/aws/en/oltp/projects/point-in-time-restore
- https://docs.databricks.com/aws/en/oltp/projects/manage-high-availability
- https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/private-link
- https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/lakebase and https://docs.databricks.com/aws/en/dev-tools/databricks-apps/lakebase
- https://docs.databricks.com/aws/en/oltp/projects/databricks-apps
- https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth
- https://docs.databricks.com/aws/en/dev-tools/databricks-apps/http-headers
- https://docs.databricks.com/aws/en/dev-tools/bundles/resources
- https://www.databricks.com/product/pricing/lakebase (client-rendered; prices not readable here)

Other:
- https://node-postgres.com/apis/pool
- https://mc.merill.net/message/AZ557991 (Azure update: Lakebase GA, March 2026; secondary source)
