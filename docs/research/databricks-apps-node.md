# Databricks Apps for a Node/TypeScript app: what the docs say on 2026-10-19, and where this repo differs

Date: 2026-10-19. Scope: the current Databricks documentation (AWS and Azure editions), the
Databricks CLI 1.20.0 installed on this machine, the `databricks` Claude plugin skills at
version 0.2.20, the AppKit template at `github.com/databricks/appkit/template` (main) and the
published `@databricks/appkit` 0.88.1 docs (`npx @databricks/appkit docs`). Nothing in this
research touched a workspace; `databricks apps manifest` reads the template from GitHub and
states "No workspace authentication is required".

## Summary

1. The documented Node layout is exactly the AppKit template: `server/server.ts` (AppKit `createApp`), `client/` (Vite, builds to `client/dist`), `config/queries/`, `app.yaml` with `command: [npm, run, start]`, `databricks.yml` with one `apps` resource, `lifecycle.started: true`, `user_api_scopes` and the bound `resources`.
2. The platform builds the app itself: for a root `package.json` it runs `npm install`, then the `build` script if one exists, then the `app.yaml` command (default `npm run start`). `dist` is never committed; the template gitignores `client/dist/` and `dist/`.
3. The runtime is Node 22.16 on Ubuntu 22.04, 6 GB / 2 vCPU by default (Large 12 GB, XLarge 48 GB), only `DATABRICKS_APP_PORT` is routable, the filesystem is ephemeral, files over 10 MB cannot be uploaded, and the proxy cuts requests at 120 s.
4. User authorization (on-behalf-of) is GA since 7 Oct 2026, on by default (the admin allowlist defaults to "All APIs"); it is declared with `user_api_scopes` (bundle key and API field, not an `app.yaml` key); the current scope names are `sql`, `sql:restricted-query`, `genie`, `model-serving`, `files`, `postgres`; the token arrives in `x-forwarded-access-token`, identity in `X-Forwarded-User` / `X-Forwarded-Email` / `X-Forwarded-Preferred-Username`.
5. AppKit runs as the service principal by default and opens a user scope only through `appkit.asUser(req)`, `.obo.sql` query files or the Genie routes (always OBO); the agents plugin's model call runs as the SP. Locally, `npm run dev` with `DATABRICKS_CONFIG_PROFILE` injects the forwarded headers itself.
6. Resources that can be bound today: SQL warehouse, secret (secret scope + key only; "Secrets in Unity Catalog" exists but no Apps page binds it), serving endpoint, Unity Gateway model service, Genie space, Lakebase (`postgres` autoscaling or `database` provisioned), job, experiment, UC table/volume/function/connection, AI Search index, another app. Each surfaces through `env: valueFrom: <resource key>`.
7. A bundle may declare any number of `apps`; nothing forbids two pointing at the same `source_code_path` with different `config.env`, but no doc shows it, and the enhanced `databricks apps deploy` flow is documented for one app per project.
8. `databricks apps run-local` is the Python path (`--prepare-environment` needs `uv`, defaults to `app.yml`); the documented Node path is AppKit's `npm run dev` against the workspace with a CLI profile, plus `databricks apps dev-remote` for a deployed backend. A local DuckDB in place of the warehouse is our own pattern, not a documented one.
9. Background work: the docs say the SP exists for "Running background tasks" but also "Offload heavy data processing ... Lakeflow Jobs for batch processing", in-memory state is lost on restart, and horizontally scaled apps duplicate in-process timers. The in-process scheduler is tolerated, not recommended.
10. Claude on Foundation Model APIs today: `databricks-claude-sonnet-5-5`, `-sonnet-5`, `-sonnet-4-6`, `-sonnet-4-5`, `-haiku-5-5`, `-haiku-4-5`, `-opus-5-5`, `-opus-5`, `-opus-4-8/4-7/4-6/4-5/4-1`, `-fable-5-1`, `-fable-5`; Sonnet 5.5 is listed for `westeurope`, `northeurope`, `swedencentral` and `switzerlandnorth` on Azure. The current OpenAI-compatible URL is `https://<host>/ai-gateway/mlflow/v1` with model `system.ai.claude-sonnet-4-5`; the older `POST /serving-endpoints/{name}/invocations` still works. An app authenticates as its SP (`DATABRICKS_CLIENT_ID`/`SECRET`, M2M OAuth), not with a static PAT.

The biggest gap: the repo has no `app.yaml`, no `databricks.yml`, no AppKit server package, a `start` script that runs `tsx` on a tree the platform will not build the way we do (two client builds, a server pinned by `BANK_PROFILE`), and a model client that expects a `DATABRICKS_TOKEN` that the platform never injects.

## What we use today

The repository of 2026-10-19, before the Python port (CAU-2165) and the app folders (CAU-2158): the Client row names its files' successors (`src/vite.config.ts`, `src/apps/<bank>/dist`), the other rows the files of that date, `server/` among them, which no longer exist. The app as built is `docs/TECHNICAL-DESIGN.md` § Repository layout and § The backend.

| Area | Repo (branch `victor/feat-synthetic-data-generator`) | Source |
|---|---|---|
| Server | Hand-written Express 5 (`express ^5.3.0`) in `server/server.ts`; `createServer()` mounts `/api/analytics`, `/api`, `/api/genie`, `/api/agents`, `/reports`, `/api/health`; listens on `PORT ?? 8000` | `server/server.ts`, `server/config.ts` |
| AppKit | `@databricks/appkit-ui ^0.88.0` only; `@databricks/appkit` is not installed | `package.json` |
| Client | React 19.3, Vite 8.3, Tailwind 4.3, one build per bank: `VITE_BANK_PROFILE=cauchy` -> `src/apps/<bank>/dist`; the dev port (5176 for Cauchy) proxies `/api` and `/reports` to 8000 | `src/vite.config.ts`, `src/apps/<bank>/profile.json` |
| Bank pin | `BANK_PROFILE` pins the server; a pinned server serves only `client/dist/<bank>` and runs only its own agents | `server/server.ts` |
| Data | DuckDB (`@duckdb/node-api`) over `data/out/<bank>.duckdb`; SQL in `config/queries/*.sql` with `:param` | `server/data/`, `config/queries/` |
| State | `data/out/app-state.duckdb` (findings), HTML reports under `data/out/reports/` | `server/agents/findings-store.ts` |
| Agents | Seven agents run in-process by `startScheduler(runner)` unless `AGENT_SCHEDULER=off` | `server/agents/scheduler.ts` |
| Model | `ModelService` seam: `AnthropicModel` (`ANTHROPIC_API_KEY`, default `claude-sonnet-5-5`), `DatabricksModel` (`DATABRICKS_HOST`, `DATABRICKS_TOKEN`, `DATABRICKS_MODEL_ENDPOINT`, posts to `/serving-endpoints/<name>/invocations`, never exercised, OA-014), `NoModel` | `server/model/` |
| Scripts | `dev`, `dev:cauchy`, `build` (tsc + both clients), `start:cauchy` (`tsx server/server.ts`), `agents`, `test`, `lint`, `screenshots`; no `start`, no `typegen`, no `typecheck` | `package.json` |
| Env | `.env` loaded by `process.loadEnvFile`; `DATABRICKS_*` variables read directly | `server/config.ts`, `server/model/index.ts` |
| Deployment files | None: no `app.yaml`, no `databricks.yml`, no `appkit.plugins.json` | repo root |
| Toolchain | Node 24.16 locally, TypeScript 7.0, Databricks CLI 1.20.0 | `node --version`, `databricks --version` |
| Memory bank | `SYSTEM-PATTERNS.md` still says "The app is not yet scaffolded" and "Layout is whatever `databricks apps init` produces"; `docs/migration.md` plans one Lakeflow job per agent, Lakebase for findings, a volume for reports | `memory-bank/`, `docs/migration.md` |

## What the docs say now

### Q1. Repo layout, `app.yaml` for a Node app, and what `databricks apps init` scaffolds

**Layout.** AppKit "Project setup" (`npx @databricks/appkit docs ./docs/development/project-setup.md`, package 0.88.1):

> Recommended structure (client/server split): `my-app/ ├── server/server.ts ├── client/index.html, vite.config.ts, src/main.tsx, App.tsx ├── config/queries/my_query.sql ├── app.yaml ├── package.json └── tsconfig.json`
>
> The AppKit `server()` plugin automatically serves: **Dev**: Vite dev server (HMR) from `client/`; **Prod**: static files from `client/dist` (built by Vite).

Server plugin (`./docs/plugins/server.md`): "Starts an Express server (default `host=0.0.0.0`, `port=8000`)"; "**Production**: auto-detects static frontend directory (checks `dist`, `client/dist`, `build`, `public`, `out`)"; config `server({ port, host, staticPath })` with `port` defaulting to `Number(process.env.DATABRICKS_APP_PORT) || 8000`.

**`app.yaml`.** The platform page (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/app-runtime, "Last updated on Sep 11, 2026"): `command` is an optional sequence, "Use this setting when you require a custom command to run your app"; without it Python apps run `python <my-app.py>` and Node.js apps run `npm run start`; "Databricks doesn't run the command in a shell, so only `DATABRICKS_APP_PORT` is substituted at runtime"; `env` is a list of `name` plus either `value` or `valueFrom`. AppKit's own configuration page shows:

```yaml
command:
  - node
  - build/index.mjs
env:
  - name: DATABRICKS_WAREHOUSE_ID
    valueFrom: sql-warehouse
```

**What `init` scaffolds today** (template files read from `github.com/databricks/appkit/template`, main, 2026-10-19):

`template/app.yaml.tmpl`:

```yaml
command: ['{{or .packageManager "pnpm"}}', 'run', 'start']
{{- if .appEnv}}
env:
{{.appEnv}}
{{- end}}
```

`template/databricks.yml.tmpl` (abridged, the comments are the template's own):

```yaml
bundle:
  name: {{.projectName}}
resources:
  apps:
    app:
      name: "{{.projectName}}"
      description: "{{.appDescription}}"
      source_code_path: ./
      # Start the app automatically on deploy.
      lifecycle:
        started: true
      user_api_scopes:      # emitted from --auth-mode / plugin scopes; legacy fallback lists
        ...                 # dashboards.genie / files.files / serving.serving-endpoints
      # Uncomment to enable on behalf of user API scopes. Available scopes: sql, genie, files, model-serving
      resources:
        ...                 # one entry per --set resource, with permission
targets:
  default:
    default: true
    workspace:
      host: {{.workspaceHost}}
```

`template/package.json` scripts: `start: NODE_ENV=production node --env-file-if-exists=./.env ./dist/server.js`; `dev: NODE_ENV=development tsx watch --tsconfig ./tsconfig.server.json --env-file-if-exists=./.env ./server/server.ts`; `build: pnpm run build:server && pnpm run build:client`; `build:server: tsc -b tsconfig.server.json && tsdown -c tsdown.server.config.ts`; `build:client: tsc -b tsconfig.client.json && vite build --config client/vite.config.ts`; `prebuild: pnpm run sync && appkit generate-types --wait`; `typegen: appkit generate-types`; `lint:ast-grep: appkit lint`; `typecheck`, `test: vitest run`. Pinned: `@databricks/appkit 0.88.1`, `@databricks/appkit-ui 0.88.1`, `@databricks/sdk-experimental 0.17.0`, `react 19.2.4`, `react-router 7.18.0`, `zod 4.3.6`, `typescript 5.9.3`, `vite: npm:rolldown-vite@7.1.14`, `tailwindcss 4.0.14`, `@types/node 24.6.0`, `packageManager: pnpm@11.0.8` (npm selectable with `--package-manager npm`). `template/_gitignore` ignores `node_modules/`, `client/dist/`, `dist/`, `build/`, `.env`, `.databricks/`. `template/.env.tmpl` writes `DATABRICKS_CONFIG_PROFILE={{.profile}}` (or `DATABRICKS_HOST`), `DATABRICKS_APP_PORT=8000`, `DATABRICKS_APP_NAME`, `FLASK_RUN_HOST=localhost`. `template/server/server.ts` renders to `createApp({ plugins: [analytics(), genie(), server(), ...] })`. `tsconfig.server.json` includes `server/**/*`, `shared/**/*`, `config/**/*`.

`databricks apps init --help` (CLI 1.20.0, local): "By default, the command uses the latest released version of AppKit"; flags `--name`, `--features`, `--set plugin.resourceKey.field=value`, `--auth-mode obo|sp` ("Default resource auth mode ... With obo, resources that cannot be accessed on behalf of the user use sp"), `--set plugin.resourceKey.authMode=obo|sp|both`, `--package-manager pnpm|npm`, `--run none|dev|dev-remote`, `--deploy`, `--skip-install`, `--output-dir`, `--template`, `--version`. The manifest (`databricks apps manifest`, version 2.0) lists plugins `agents` (beta), `aiSearch` (beta), `analytics`, `files`, `genie`, `jobs`, `lakebase`, `server` (`requiredByTemplate: true`), `serving` (`deprecated: true`, "DEPRECATED: use the agents plugin instead"). Required resources and env: `analytics.sql-warehouse.id` -> `DATABRICKS_WAREHOUSE_ID` (CAN_USE, scope `sql`); `genie.genie-space.id` -> `DATABRICKS_GENIE_SPACE_ID` (CAN_RUN, scope `genie`); `serving.serving-endpoint.name` -> `DATABRICKS_SERVING_ENDPOINT_NAME` (CAN_QUERY, scope `model-serving`); `agents` optional `agents-serving-endpoint` (same env), `agents-mlflow-experiment` -> `MLFLOW_EXPERIMENT_ID`, `agents-skills` volume; `lakebase.postgres` `project`/`branch`/`database` (CAN_CONNECT_AND_CREATE) with `PGHOST`/`PGDATABASE` injected; `jobs.job.id` -> `DATABRICKS_JOB_ID` (CAN_MANAGE_RUN). Template scaffolding rules: must "Treat `databricks apps init` output as starter code, not requirements; adapt or replace it to match the requested app" and "Keep all secrets and credentials only in app.yaml, databricks.yml, and/or .env"; never "embed secrets in files that will go to the client-bundle".

`databricks apps validate --help`: "Node.js projects (package.json): installs dependencies and runs typegen, lint:ast-grep, typecheck, build, and test scripts when present"; "For AppKit projects (appkit.plugins.json), it first checks that resources accessed on behalf of the user are not app-only and that their scopes are in user_api_scopes."

### Q2. App resources, env vars, and Unity Catalog secrets

https://docs.databricks.com/aws/en/dev-tools/databricks-apps/resources ("Last updated on Oct 2, 2026") lists, with default resource keys and permission levels: Databricks app (`app`, Can use); Genie Agent (`genie-space`, Can view / Can run / Can edit / Can manage); Lakebase database (`postgres` for Autoscaling, `database` for Provisioned, Can connect and create); Lakeflow job (`job`); MLflow experiment (`experiment`); Model serving endpoint (`model`, Can view / Can query / Can manage); Unity Gateway model service (`model`, Can execute); Secret (`secret`, Can read / write / manage); SQL warehouse (`sql-warehouse`, Can use / Can manage); UC connection (`connection`); UC table (`table`, Select / Modify); UDF (`function`); UC volume (`volume`, Can read / Can read and write); AI Search index (`vector-search-index`). "the app's service principal accesses these resources"; the adder needs "Can manage" on the resource and the app.

Bundle keys (https://docs.databricks.com/aws/en/dev-tools/bundles/resources, "Last updated on Oct 10, 2026"): each `resources` item is one of `app`, `database`, `experiment`, `genie_space`, `job`, `postgres`, `secret` (`scope`, `key`, permission READ/WRITE/MANAGE), `serving_endpoint` (`name`, CAN_QUERY/CAN_MANAGE/CAN_VIEW), `sql_warehouse` (`id`, CAN_USE/CAN_MANAGE/IS_OWNER), `uc_securable` (`securable_full_name`, `securable_type` VOLUME/TABLE/FUNCTION/CONNECTION/MODEL_SERVICE). "for volumes, tables, and functions, the app's service principal also needs `USE CATALOG` and `USE SCHEMA` ... Databricks grants these automatically when the securable is added as an app resource."

How they surface (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/environment-variables, "Oct 9, 2026"): `valueFrom` resolves to the app name; Genie space ID; Lakebase Autoscaling endpoint path `projects/.../endpoints/ep123`; Lakebase Provisioned host; job ID; experiment ID; serving endpoint name; "Decrypted secret value"; warehouse ID; connection name; table full name; volume path `/Volumes/catalog/schema/volume`; model service full name; function full name; index full name. "avoid putting secret values in the `value` field and use `valueFrom` instead". Platform-injected variables (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/system-env, "Sep 11, 2026"): `DATABRICKS_APP_NAME`, `DATABRICKS_WORKSPACE_ID`, `DATABRICKS_HOST`, `DATABRICKS_APP_PORT`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET`.

**Unity Catalog secrets.** https://docs.databricks.com/aws/en/dev-tools/databricks-apps/secrets ("Sep 11, 2026"): "Databricks apps supports secrets stored in secret scopes"; you "choose a secret scope, and select a secret key"; permissions are per scope; "create a separate secret scope for each app". The word "Unity Catalog" does not appear on that page. https://docs.databricks.com/aws/en/security/secrets/ points to "Secrets in Unity Catalog" ("To store and govern secrets as Unity Catalog securable objects using the three-level namespace") but does not mention Apps, and the bundle `secret` resource takes only `scope` and `key`. Conclusion: today an app binds a secret-scope secret, not a UC secret. For a foundation model on the same workspace no secret is needed at all (the SP authenticates with its injected client credentials); a secret is only needed for an external key such as `ANTHROPIC_API_KEY`.

### Q3. User authorization / on-behalf-of

Setting name: `user_api_scopes`. Azure page (https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/auth, `ms.date` 2026-10-09; AWS twin "Last updated on Oct 9, 2026"): "Pass `user_api_scopes` when creating or updating an app: `databricks apps create <app-name> --json '{"user_api_scopes": ["sql", "files"]}'`" and `databricks apps create-update <app-name> --json '{"update_mask": "user_api_scopes", "app": {"user_api_scopes": [...]}}'`. In a bundle it is the app key `user_api_scopes` ("The user API scopes", bundles resources page). It is not an `app.yaml` key.

Scopes: "Azure Databricks Apps supports the following Azure Databricks API scopes: `ai-functions`, `ai-gateway`, `apps`, `files`, `genie`, `model-serving`, `postgres`, `sql`, `vector-search`, `sql:restricted-query` (execute read-only SQL queries)"; SDK scopes `catalog.catalogs`, `catalog.connections`, `catalog.schemas`, `catalog.tables`, `workspace.workspace` with an optional `:read` modifier. Deprecated: `dashboards.genie` -> `genie`; `files.files` -> `files`; `serving.serving-endpoints` and `serving.serving-endpoints-data-plane` -> `model-serving`; all `sql.*` -> `sql`. Defaults when none are chosen: `iam.access-control:read`, `iam.current-user:read`, which "don't permit access to data or compute resources". "if the app requests only the `sql` scope, it can't access model serving endpoints, even if the user could outside the app."

Enablement: "Workspace admins can control which OAuth scopes app developers are allowed to add ... Settings > Development > Apps > Restrict OAuth scopes for apps to selected values ... The default value is **All APIs**, which allows all supported scopes. Selecting **None** disables user authorization." CLI: `databricks workspace-settings-v2 get-public-workspace-setting allowedAppsUserApiScopes`. "Account admins can add scopes to apps even if those scopes aren't in the workspace allowlist." The GA blog (https://www.databricks.com/blog/now-ga-building-permission-aware-databricks-apps-behalf-user-authorization, 7 Oct 2026): "Now generally available, on-behalf-of-user (OBO) authorization makes it possible to build apps ..."; the allowlist "defaults to all supported APIs". No preview switch to flip. Users "consent one time per app and set of scopes". The skill's platform guide adds the error text to recognise: "`user token passthrough not enabled` ... Declare `user_api_scopes` on the app — user authorization is GA and on by default, no admin toggle."

Headers: auth page, Express example: `const userAccessToken = req.header('x-forwarded-access-token');`. https://docs.databricks.com/aws/en/dev-tools/databricks-apps/http-headers ("Sep 11, 2026"): `X-Forwarded-Host`, `X-Forwarded-Preferred-Username` ("The user name provided by the IdP"), `X-Forwarded-User` ("The user identifier provided by the IdP"), `X-Forwarded-Email`, `X-Real-Ip`, `X-Request-Id`. "The forwarded user token is scoped to the workspace where the app runs."

What AppKit does with it (`./docs/plugins/execution-context.md`, 0.88.1): "AppKit uses the service principal by default. Open a caller scope when an operation should use the requesting user's Databricks permissions." `appkit.asUser(req).run(async (kit) => kit.analytics.query("orders"))` or `appkit.asUser(req).analytics.query("orders")`. "The Apps proxy supplies `x-forwarded-access-token` and `x-forwarded-user`, both required in production. `x-forwarded-email` is optional." Per surface: Genie routes run as the signed-in user; `.obo.sql` analytics files run as the user; plain `.sql`, Files and other plugin calls run as the SP; "Agents HTTP routes: the model (LLM) call — app service principal"; plugin-toolkit tool calls — user; "Production never falls back when credentials are missing" (development falls back with a `DEV_OBO_FALLBACK` marker). "The manifest capability contract keeps `secret`, `database`, and `postgres` app-only". Scopes needed by surface, from the manifest: analytics `sql`, genie `genie`, serving/agents `model-serving`, files `files`, lakebase per-user `postgres`.

### Q4. Two apps from one repo, and who builds

Bundle: `resources.apps` is a map ("apps: <app-name>: <app-field-name>: <app-field-value>"), so several apps are allowed; each app has its own `source_code_path`, `config` ("App configuration commands and environment variables", i.e. `command` and `env` inside `databricks.yml`), `resources`, `user_api_scopes`, `permissions`, `compute_size` ("`MEDIUM`, `LARGE`, or `XLARGE` but depend on workspace configuration"), `compute_min_instances`/`compute_max_instances`, `lifecycle`, `git_source`. The page "does not say whether multiple apps may share a `source_code_path`" and no example shows it. The skill's other-frameworks guide documents `config:` in `databricks.yml` as the per-app runtime override:

```yaml
resources:
  apps:
    my-app:
      name: my-app
      source_code_path: .
      config:
        command: ['python', 'app.py']
        env:
          - name: DATABRICKS_WAREHOUSE_ID
            valueFrom: sql-warehouse
```

with the rules "Always provide BOTH `app.yaml` AND `databricks.yml` config: UI deployments use app.yaml; DABs uses databricks.yml" and "Never use `${var.xxx}` in config env values: Variables are NOT resolved in config — values appear literally".

Who builds (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/deploy, "Sep 23, 2026"), for a root `package.json`: Node dependencies are installed first ("If `pnpm-lock.yaml` exists, pnpm runs with a frozen lockfile; otherwise npm installs"); then Python deps if present; "A `build` script runs if defined in `package.json`"; then "The command in `app.yaml` runs. For npm apps with no command, `npm run start` runs. pnpm apps must define a command." The page does not require `dist` to exist before upload. Upload paths: `databricks sync --watch . /Workspace/Users/<you>/my-app` then `databricks apps deploy my-app --source-code-path <workspace path>`, or Git: `databricks apps deploy my-app --git-branch main` / `--git-tag` / `--git-commit`, "For commit SHA references, Databricks always deploys that specific commit." Modes: `--mode AUTO_SYNC|SNAPSHOT` (CLI reference, `ms.date` 2026-09-23). The enhanced project flow (`databricks apps deploy --help`): "When run from a Databricks Apps project directory (containing databricks.yml) without an APP_NAME argument ... 1. Validates the project 2. Deploys the project to the workspace 3. Runs the app"; AppKit's app-management page phrases it as "Builds the frontend (`npm run build`), Deploys the bundle to the workspace, Runs the app". CI (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/cicd-github-actions, "Oct 7, 2026"): `bundle validate`, `bundle deploy`, then `bundle run my_app` because "`databricks bundle deploy` uploads source code and updates resources, but it doesn't restart the app process." Constraints that bite a two-build repo: "App files can't exceed 10 MB" (app-development page), "Apps must start within 10 minutes (including dependency installation)" and "Only `DATABRICKS_APP_PORT`" (skill platform guide), "Do NOT include `node_modules/` in source code" (other-frameworks guide).

### Q5. Local development against the workspace

`databricks apps run-local --help` (CLI 1.20.0): "Run an app locally ... starts an app locally"; `--app-port` (default 8000), `--port` "Port on which to run the app proxy (default 8001)", `--entry-point` "Defaults to app.yml", `--env`, `--debug`, `--prepare-environment` "Requires 'uv' to be installed". The Databricks Connect apps tutorial ("Sep 16, 2026") describes it as "installs all dependencies and prepares the virtual environment, then starts the app and the debugger on port 5678" for a Dash app; no Node example exists anywhere in the docs. The documented Node path is AppKit's: configuration page "Option 1: Databricks CLI authentication (recommended): `databricks auth login --host [host] --profile [profile-name]` ... `DATABRICKS_CONFIG_PROFILE=my-profile npm run dev`"; option 3 a `.env` with `DATABRICKS_HOST`, `DATABRICKS_TOKEN`, `DATABRICKS_WAREHOUSE_ID`. Execution-context page: "In development, the server automatically adds `x-forwarded-access-token`, `x-forwarded-user`, and optional email headers before plugin routes and custom routes run. No separate proxy, target, or port is needed." "Automatic injection runs only in `NODE_ENV=development` and only for same-origin loopback requests"; "It emulates user credentials, not platform consent, scope enforcement, or resource provisioning." `databricks apps dev-remote` ("Run AppKit app locally with WebSocket bridge to remote server"; Vite on 5173) hot-reloads `client/` and `config/queries/*.sql` against a deployed backend; "Backend code is not hot-reloaded."

Our split (DuckDB locally, warehouse when deployed) is not documented anywhere; the AppKit docs assume the dev server queries the real warehouse, and the SYSTEM-PATTERNS risk "AppKit has no local data backend" remains true. The closest documented analogue is the components' data mode (`<BarChart data={rows} />`) for fixtures.

### Q6. Background work, long-running work, limits

Auth page (Azure): the service principal "supports scenarios like background processing or automated tasks"; use cases "Running background tasks". Best practices (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/best-practices, "Sep 11, 2026"): "Avoid synchronous requests that wait for operations to complete, which can time out"; "Offload heavy data processing to these services to avoid performance issues", naming "Lakeflow Jobs for batch processing"; "Log to stdout and stderr"; avoid local log files. Key concepts ("Sep 11, 2026"): "Apps don't preserve in-memory state after restarts"; local file system data is lost on restart; statuses Running / Stopped / Deploying / Crashed, no documented auto-stop (the template README says "apps stop after a period of inactivity" but no docs page gives a timeout). Horizontal scaling (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/horizontal-scaling, "Sep 25, 2026"): 1 to 5 instances, "Databricks recommends at least 2 instances for availability", "Session affinity is best-effort", "Don't store anything in instance-local state that you can't reconstruct or fetch from a durable store"; nothing on schedulers, which means an in-process timer would run once per instance. Compute (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/compute-size, "Sep 25, 2026"): Medium up to 2 vCPU / 6 GB / 0.5 DBU/h (default), Large 4 / 12 GB / 1, XLarge 12 / 48 GB / 3. Limits: 100 apps per workspace (resources/limits, "Oct 16, 2026"); skill platform guide: 10 MB per file, "SIGTERM → 15 seconds to shut down → SIGKILL", "Apps must start within 10 minutes", "The Databricks Apps reverse proxy enforces a 120-second per-request timeout (NOT configurable)", "SSE streaming: Responses may be buffered", "WebSockets: Bypass the 120s limit". AppKit's own answer for in-app background logic is a custom plugin ("If you need custom API routes or background logic, implement an AppKit plugin", `./docs/plugins/custom-plugins.md`) and the `jobs()` plugin to trigger Lakeflow jobs ("All operations run as the app's service principal ... CAN_MANAGE_RUN").

### Q7. Versions

`npm view` on 2026-10-19: `@databricks/appkit` 0.88.1 (`dist-tags.latest`, modified 2026-10-15), `@databricks/appkit-ui` 0.88.1 (peer `react ^18 || ^19`), `@databricks/lakebase` 0.6.0. AppKit 0.88.1 depends on `express 4.22.2`, `vite: npm:rolldown-vite@7.1.14`, `zod 4.3.6`, `@databricks/sdk-experimental 0.17.0`, `pg 8.18.0`; peer deps `vitest >=3`. The template pins `@types/express 5.0.5` for route typings but the embedded server is Express 4; an app's own `express ^5` is only used if it mounts its own instance. Node: the platform provides "Node.js 22.16" and "No Node.js libraries are pre-installed" (system-env page); AppKit docs require "Node.js v22+"; developers.databricks.com quickstart says "Node.js 22.16+". Node 22.16 does not run `.ts` files without a flag (unflagged type stripping arrived in 22.18), so the start command must point at compiled JS or run through `tsx`. Package manager: npm or pnpm only (`validate --help`), detected from the lockfile or `packageManager`. CLI floor: AppKit docs say 1.0.0; the skill says 0.294.0; installed 1.20.0. The skill forbids pinning AppKit by hand: "never override the `@databricks/appkit` or `@databricks/appkit-ui` version in `package.json` — `databricks apps init` sets the correct version."

### Q8. Foundation Model API from an app

Claude endpoints (https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/supported-models, "Oct 16, 2026"; Azure twin `ms.date` 2026-10-13 lists the same): `databricks-claude-haiku-5-5`, `databricks-claude-haiku-4-5`, `databricks-claude-sonnet-5-5`, `databricks-claude-sonnet-5`, `databricks-claude-sonnet-4-6`, `databricks-claude-sonnet-4-5`, `databricks-claude-fable-5-1`, `databricks-claude-fable-5`, `databricks-claude-opus-5-5`, `databricks-claude-opus-5`, `databricks-claude-opus-4-8`, `databricks-claude-opus-4-7`, `databricks-claude-opus-4-6`, `databricks-claude-opus-4-5`, `databricks-claude-opus-4-1`. Fable: "Customers who opt out of data retention cannot use Claude Fable 5.1" (30-day retention). Azure regions (https://learn.microsoft.com/en-us/azure/databricks/unity-gateway/model-region-availability, `ms.date` 2026-10-16): `westeurope`, `northeurope`, `swedencentral`, `switzerlandnorth` list `databricks-claude-sonnet-5-5` without a marker; `uksouth` lists it with "⥂ This model is supported based on GPU availability and requires cross geography routing to be enabled"; `eastus`/`eastus2` list all of them. The first column of that table is inferred to be pay-per-token (header truncated in the fetch).

URLs. Query chat models (https://docs.databricks.com/aws/en/machine-learning/model-serving/query-chat-models, "Oct 12, 2026"): OpenAI client with `base_url="https://example.staging.cloud.databricks.com/ai-gateway/mlflow/v1"`, `api_key` a Databricks token, `model="system.ai.claude-sonnet-4-5"`; REST `https://<workspace_host>.databricks.com/ai-gateway/mlflow/v1/chat/completions`; `databricks_openai.DatabricksOpenAI()` configures auth itself; `WorkspaceClient().serving_endpoints.query(name="system.ai.claude-sonnet-4-5", ...)`. Use-foundation-models (Azure, `ms.date` 2026-10-13): "Model Serving uses a unified OpenAI-compatible API"; REST "POST /serving-endpoints/{name}/invocations"; "The Databricks REST API is OpenAI-compatible and differs from the Anthropic API" (`choices`, `finish_reason` `stop`/`length`/`tool_calls`); prompt caching through `cache_control` on Databricks-hosted Claude; the tip "If you're getting started and want to call an LLM, use model services in Unity Gateway". AppKit's agents doc names the Responses API at `/ai-gateway/mlflow/v1/responses`. The model-serving skill reference notes the AI Gateway host form `https://<workspace-id>.ai-gateway.cloud.databricks.com/mlflow/v1` for off-platform clients and says "AI Gateway URL uses /mlflow/v1 path, NOT /openai/v1".

Authentication from an app. Auth page: "Databricks automatically injects service principal credentials into the app's environment ... `DATABRICKS_CLIENT_ID` ... `DATABRICKS_CLIENT_SECRET` ... the SDKs follow unified authentication and automatically detect credentials in the environment." Use-foundation-models: "Databricks recommends that you use machine-to-machine OAuth tokens for authentication during production." Resource binding: `serving_endpoint: { name, permission: CAN_QUERY }` or `uc_securable` with `securable_type: MODEL_SERVICE`; the manifest's serving/agents resource maps to env `DATABRICKS_SERVING_ENDPOINT_NAME` and scope `model-serving`. Which identity: AppKit's execution-context table, "Agents HTTP routes: the model (LLM) call — app service principal — the model adapter builds its own service-principal client"; the user token is only needed if the model is called as the user (then `model-serving` must be in `user_api_scopes` and "Each user needs the `model-serving` user API scope on the app, and `CAN_QUERY` on any custom serving endpoint the agent calls"). The skill's rule for picking a model: "always list at runtime instead of hard-coding names ... pick the highest-numbered Claude Sonnet for agents".

## Gaps and recommended changes (ranked)

1. **No deployment manifest.** Add `app.yaml` (`command: ['npm', 'run', 'start']`, `env` with `valueFrom: sql-warehouse`, `valueFrom: genie-space`, `valueFrom: serving-endpoint`, and a plain `BANK_PROFILE` value) and `databricks.yml` with two `apps` entries (`book-desk-cauchy`; names stay under 26 characters), both `source_code_path: ./`, `lifecycle: { started: true }`, `user_api_scopes: [sql, genie]` (add `model-serving` only if the model is ever called as the user), each with its own `resources` (its bank's warehouse, Genie space, the FMAPI endpoint) and `config.env` carrying `BANK_PROFILE: cauchy`. Keep `app.yaml` for UI deploys and `config:` in the bundle for CLI deploys, as the skill requires. Files: new `app.yaml`, new `databricks.yml`. Confirm with a `databricks bundle validate --profile <PROFILE>` that two apps may share a path; if the enhanced `apps deploy` flow refuses two apps, fall back to `bundle deploy` plus `bundle run <app>` per app (the CI page's sequence).
2. **The server must become an AppKit app or ship a `start` the platform can run.** Today `start:cauchy` runs `tsx server/server.ts` and there is no `start`; the platform runs `npm run start` on Node 22.16. Preferred: install `@databricks/appkit` (version set by `databricks apps init`, not by hand), move `server/server.ts` to `createApp({ plugins: [server(), analytics(), genie(), bookDesk()] })` with the agents, findings and reports routes as an in-repo plugin (`npx @databricks/appkit plugin create --placement in-repo`), build the server with `tsdown` to `dist/server.js`, and set `start` to `NODE_ENV=production node ./dist/server.js`. The AppKit `server()` plugin then serves `client/dist` and reads `DATABRICKS_APP_PORT`. Files: `server/server.ts`, `package.json`, new `tsdown.server.config.ts`, `tsconfig.server.json`/`tsconfig.client.json`, `appkit.plugins.json` (generated by `appkit plugin sync`).
3. **One client build per bank conflicts with the platform build.** The platform runs the single `build` script once per app; building both banks on every deploy doubles the start time and the 10 MB/10 min budgets matter. Options: (a) keep two builds but make `build` read `BANK_PROFILE` (`VITE_BANK_PROFILE=${BANK_PROFILE}`) so each app builds only its bank into `client/dist` where the server plugin expects it; (b) one build that reads the bank from `/api/health` at runtime (the brand tokens are already `html[data-bank]` CSS blocks). Option (a) is the smaller change. Files: `client/vite.config.ts` (`outDir: dist`, drop the per-bank folder), `package.json`, `server/server.ts` (drop `client/dist/<bank>`).
4. **The model client cannot authenticate when deployed.** `DatabricksModel` needs `DATABRICKS_TOKEN`; the platform injects `DATABRICKS_CLIENT_ID`/`DATABRICKS_CLIENT_SECRET` instead. Replace the static token with the SDK's unified auth (`Config` from `@databricks/sdk-experimental`, already a dependency of AppKit, or AppKit's `getWorkspaceClient()`), read the endpoint from `DATABRICKS_SERVING_ENDPOINT_NAME` (the manifest's env name), bind the endpoint as `serving_endpoint` with `CAN_QUERY`, and default to `databricks-claude-sonnet-5-5` (listed for West and North Europe) with the OpenAI-shaped `/serving-endpoints/<name>/invocations` call the class already makes, or move to `/ai-gateway/mlflow/v1` with `system.ai.claude-sonnet-5-5` once a model service exists. Locally, `MODEL_PROVIDER=databricks` with `DATABRICKS_CONFIG_PROFILE` should also work, so OA-014 can be closed without a deploy. Files: `server/model/databricks-model.ts`, `server/model/index.ts`, `app.yaml`.
5. **Findings and reports live on an ephemeral disk.** `data/out/app-state.duckdb` and `data/out/reports/` vanish on restart and cannot be uploaded (10 MB cap, gitignored). Follow `docs/migration.md`: Lakebase Autoscaling (`postgres` resource, `@databricks/lakebase`, `CAN_CONNECT_AND_CREATE`) for findings, a UC volume (`uc_securable` VOLUME, `files` plugin or `valueFrom: volume` path) for reports. Files: `server/agents/findings-store.ts`, `server/agents/report.ts`, `databricks.yml`, `app.yaml`.
6. **The in-process scheduler is a deviation.** The docs allow background tasks under the SP but recommend Lakeflow Jobs for batch work, lose in-memory state on restart and duplicate timers across instances. Short term: keep `startScheduler` but set `compute_min_instances: 1` / `compute_max_instances: 1` (or leave scaling off) and make runs idempotent per (bank, as-of month); medium term: one Lakeflow job running `npm run agents -- --profile <bank>` and the `jobs()` plugin to trigger it from the UI, as `docs/migration.md` already plans. Files: `server/agents/scheduler.ts`, `databricks.yml`, later `resources/*.yml` for the job.
7. **Port and host.** `server/config.ts` reads `PORT`; the platform sets `DATABRICKS_APP_PORT` and only that port is routable; bind `0.0.0.0`. With AppKit's `server()` this is automatic; otherwise `Number(process.env.DATABRICKS_APP_PORT ?? process.env.PORT ?? 8000)`. File: `server/config.ts`.
8. **Queries stay SP-side or go user-side deliberately.** AppKit runs `.sql` files as the SP; renaming a file to `.obo.sql` runs it as the user and needs `sql` in `user_api_scopes`. For a demo over synthetic data, SP execution (no consent screen, no per-user grants) is the simpler default; keep `user_api_scopes` to `genie` (Genie routes are always OBO) plus `sql` only if a per-user screen is wanted. Files: `config/queries/*.sql`, `databricks.yml`.
9. **Toolchain drift from the template.** Local Node 24 / TypeScript 7 / Vite 8 versus platform Node 22.16 and the template's TypeScript 5.9 / rolldown-vite 7.1: run `npm run build` under Node 22 once (`nvm use 22.16`), add an `engines` field, and consider an `.nvmrc`. `npm run lint` calls an uninstalled `eslint` (OA-009); the template ships `eslint 9.39.1` plus `appkit lint`, which `validate` runs. Files: `package.json`, new `.nvmrc`.
10. **Memory bank is out of date.** `SYSTEM-PATTERNS.md` § Toolchain says the layout comes from `databricks apps init` and AppKit versions "are set by `databricks apps init`", while the code is a hand-written Express server; § Local setup step 3 still says the app is unscaffolded. Rewrite § Shape and § Toolchain to the two-app bundle once decisions 1 to 3 are taken, and record the DuckDB-local split in § Decisions as a deliberate deviation. Files: `memory-bank/SYSTEM-PATTERNS.md`, `memory-bank/ACTIVE-CONTEXT.md` (close OA-014 when 4 lands).
11. **No secret needed for the model when it is Databricks-hosted**; if the Anthropic key is ever used in the deployed app, it must come from a secret scope (`secret` resource, `valueFrom`), never a `value`. File: `app.yaml`.

## Open questions for Victor

1. One bundle with two `apps` entries sharing `source_code_path: ./`, or two bundle targets (`-t cauchy`, one per bank) each deploying one app? Targets keep one app per `databricks apps deploy` run (the documented flow); two entries keep one deploy for both but are undocumented. Needs a `bundle validate` on the `acc` profile to settle.

    Open action: OA-025 (bundle shape).

2. Which Azure region is the `acc` workspace in? Sonnet 5.5 is listed plainly for West/North Europe, Sweden Central and Switzerland North; UK South needs cross-geo routing enabled.

    Open action: OA-023 (workspace region).

3. Should the warehouse queries run as the service principal (no consent prompt, simplest demo) or as the user (`.obo.sql`, `sql` scope, row filters)? The demo story has no per-user data today.

    Open action: OA-018 (on-behalf-of scope).

4. Do we adopt AppKit's server now (recommendation 2) or keep hand-written Express with `tsdown` and only the `start` fix? The former removes `server/routes/analytics.ts` and the Genie proxy; the latter keeps the DuckDB seam cheap.

    Victor, 2026-10-19: neither; the server becomes a FastAPI app that serves the API and the built React client (CAU-2165), so the AppKit server and the Express `start` fix both fall away.

5. Model surface: the existing `DatabricksModel` (chat completions on `/serving-endpoints`) is enough for the narrator; the AppKit `agents()` plugin (beta) would replace `ModelGenie` with Genie or an agent. Which for the pitch?

    Victor, 2026-10-19: Claude through the Anthropic API behind the `ModelService` seam, with the key from `.env` locally and the Unity Catalog secret on Databricks; the agents are Python on the MLflow `ResponsesAgent` interface; the AppKit `agents()` plugin does not apply after the port.

6. Keep the scheduler in-app for the demo (single instance, idempotent) or move to a Lakeflow job before the first deploy?

    Victor, 2026-10-19: the jobs are Python and the project's closing condition reads "the daily OKR email and the dashboard refresh job run from Databricks", so the schedule is a Lakeflow job; the in-process scheduler goes with the Python port (CAU-2165).

7. Should the Anthropic key ever reach the deployed app (secret scope) or is the Databricks-hosted Claude the only deployed model?

    Victor, 2026-10-19: yes, from the Unity Catalog secret `book_desk_<bank>.secrets.anthropic_api_key`; the Databricks-hosted model is a later switch.

8. `data/out/*.duckdb` are gitignored and over 10 MB; confirm the data path remains "volume upload + CTAS" and that the app never ships DuckDB files.

    Victor, 2026-10-19: in dev one DuckDB instance holds everything; on Databricks the data lives in Delta tables in `book_desk_<bank>` (the publish is CAU-2160); no DuckDB file ships with an app.

## Sources

Databricks docs (AWS edition unless noted; dates as printed on the page):

- Databricks Apps overview, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/ (Sep 16, 2026)
- Key concepts, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/key-concepts (Sep 11, 2026)
- Configure app execution (`app.yaml`), https://docs.databricks.com/aws/en/dev-tools/databricks-apps/app-runtime (Sep 11, 2026)
- Environment variables and `valueFrom` reference, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/environment-variables (Oct 9, 2026)
- Apps environment (Node 22.16, injected variables), https://docs.databricks.com/aws/en/dev-tools/databricks-apps/system-env (Sep 11, 2026)
- Add resources, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/resources (Oct 2, 2026)
- Secrets, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/secrets (Sep 11, 2026); Secret management, https://docs.databricks.com/aws/en/security/secrets/ (Sep 11, 2026)
- Configure authorization, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth (Oct 9, 2026) and https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/auth (ms.date 2026-10-09)
- HTTP headers, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/http-headers (Sep 11, 2026)
- Develop apps, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/app-development (Sep 11, 2026)
- Deploy apps, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/deploy (Sep 23, 2026)
- CI/CD with GitHub Actions, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/cicd-github-actions (Oct 7, 2026)
- Best practices, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/best-practices (Sep 11, 2026)
- Compute size, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/compute-size (Sep 25, 2026); Horizontal scaling, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/horizontal-scaling (Sep 25, 2026); Resource limits, https://docs.databricks.com/aws/en/resources/limits (Oct 16, 2026)
- Bundle resources (`apps`), https://docs.databricks.com/aws/en/dev-tools/bundles/resources (Oct 10, 2026); Bundle settings, https://docs.databricks.com/aws/en/dev-tools/bundles/settings (Sep 11, 2026); Apps bundle tutorial, https://docs.databricks.com/aws/en/dev-tools/bundles/apps-tutorial (Sep 11, 2026)
- Databricks Connect apps tutorial (`run-local`), https://docs.databricks.com/aws/en/dev-tools/databricks-connect/python/tutorial-apps (Sep 16, 2026)
- CLI `apps` command group, https://learn.microsoft.com/en-us/azure/databricks/dev-tools/cli/reference/apps-commands (ms.date 2026-09-23)
- Foundation Model APIs supported models, https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/supported-models (Oct 16, 2026) and https://learn.microsoft.com/en-us/azure/databricks/machine-learning/foundation-model-apis/supported-models (ms.date 2026-10-13)
- Model availability by region (Azure), https://learn.microsoft.com/en-us/azure/databricks/unity-gateway/model-region-availability (ms.date 2026-10-16)
- Use foundation models, https://learn.microsoft.com/en-us/azure/databricks/machine-learning/model-serving/score-foundation-models (ms.date 2026-10-13); Query chat models, https://docs.databricks.com/aws/en/machine-learning/model-serving/query-chat-models (Oct 12, 2026); Foundation model REST API reference, https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/api-reference (Oct 2, 2026); Model services, https://docs.databricks.com/aws/en/ai-gateway/model-services/ (Oct 7, 2026)
- Blog, "Now GA: building permission-aware Databricks Apps with on-behalf-of user authorization", https://www.databricks.com/blog/now-ga-building-permission-aware-databricks-apps-behalf-user-authorization (7 Oct 2026)
- developers.databricks.com AppKit pages, https://developers.databricks.com/docs/apps/quickstart.md and https://developers.databricks.com/docs/apps/development.md (undated)

AppKit (`npx @databricks/appkit@latest docs`, package 0.88.1, published 2026-10-15): `./docs/configuration.md`, `./docs/development/project-setup.md`, `./docs/development/local-development.md`, `./docs/development/remote-bridge.md`, `./docs/app-management.md`, `./docs/plugins/server.md`, `./docs/plugins/execution-context.md`, `./docs/plugins/custom-plugins.md`, `./docs/plugins/genie.md`, `./docs/plugins/model-serving.md`, `./docs/plugins/agents.md`, `./docs/plugins/manifest.md`, `./docs/faq.md`. Template files from https://github.com/databricks/appkit/tree/main/template (`app.yaml.tmpl`, `databricks.yml.tmpl`, `package.json`, `server/server.ts`, `.env.tmpl`, `.env.example.tmpl`, `_gitignore`, `tsdown.server.config.ts`, `tsconfig.server.json`, `client/vite.config.ts`, `README.md.tmpl`), read 2026-10-19.

Local commands (no workspace contact): `databricks --version` (v1.20.0); `databricks apps --help`, `apps init --help`, `apps run-local --help`, `apps validate --help`, `apps manifest --help`, `apps deploy --help`; `databricks apps manifest` (template manifest v2.0 from GitHub); `npm view @databricks/appkit`, `npm view @databricks/appkit-ui`, `npm view @databricks/lakebase`; `node --version` (v24.16.0).

Skills, `/Users/victorkuznetsov/.claude/plugins/cache/claude-plugins-official/databricks/0.2.20/skills/`: `databricks-apps/SKILL.md` (v0.1.3) and `references/platform-guide.md`, `references/other-frameworks.md`, `references/appkit/{overview,appkit-sdk,custom-endpoints,genie,model-serving,jobs,lakebase}.md`; `databricks-core/SKILL.md`; `databricks-model-serving/SKILL.md` and `references/off-platform-streaming.md`; `databricks-apps-python/SKILL.md` and `references/1-authorization.md`, `references/2-app-resources.md`.
