# Promoting the Book Desk to Azure Databricks with a bundle

Research note, 2026-10-19. Sources are the Databricks docs as published on 2026-10-19 (AWS and
Azure variants), the installed Databricks CLI (v1.20.0) help text and `databricks bundle schema`,
the `databricks` plugin 0.2.20 skills (dabs, apps, lakebase, core), the official
`databricks/bundle-examples` and `databricks/appkit` repositories on GitHub, and the sibling
`course-assistant` bundle as the Cauchy reference. No profile was used. One disclosure: a probe of
`bundle validate` against a target whose `workspace.host` was the acc workspace, run with the
config file pointed at a missing path to prove that validate needs credentials, fell through to the
Azure CLI login on this laptop and made one read-only `current-user` call to the acc workspace. It
proves `az login` already reaches that workspace; nothing was written.

## Summary

1. The bundle shape is settled: two `apps` resources with `source_code_path: .`, each with its own
   `config.command` and `config.env` (the bank pin), plus `jobs`, `postgres_*` Lakebase
   resources, a `volumes` resource, and variables overridden per target. The YAML is in Q1.
2. The platform builds the Node app on deploy (`npm install`, `npm run build`, then the `app.yaml`
   or `config.command`); it does not take a built artifact. Node 22.16; build packages must be in
   `dependencies`, and `devDependencies` are skipped when `NODE_ENV=production`.
3. There is no "laptop-only" target: `bundle validate` needs workspace credentials even with no
   host (proved offline). Model `acc` as `mode: production` with `host` and `root_path`, and give
   a laptop its own prefixed copy with a `mode: development` target on the same host if wanted.
4. CI is documented for exactly our case on Azure: account-level service principal federation
   policy, `DATABRICKS_AUTH_TYPE=github-oidc` plus `DATABRICKS_HOST` and `DATABRICKS_CLIENT_ID` as
   repository variables, `id-token: write`, `bundle validate`, `bundle deploy`, then
   `bundle run <app>` because deploy alone does not restart the app.
5. This repo was created on 2026-10-13, after GitHub's 2026-07-15 cutoff, so its OIDC subject
   is the immutable form `repo:CauchyIO@230841692/aibi-demo-app@1418019430:environment:<env>`.
6. The CLI resolves the token audience from the workspace's `/.well-known/databricks-config`
   unless `DATABRICKS_TOKEN_AUDIENCE` is set; the Azure docs default the policy audience to the
   account id. Pick one deliberately (the sibling repo chose the workspace audience).
7. Lakebase in a bundle today means `postgres_projects` (+ `postgres_roles`, `postgres_databases`,
   `postgres_catalogs`) and the app resource `postgres`; `database_instances` is legacy and the docs
   now recommend `postgres_projects`. The acc workspace region must be on the Lakebase list.
8. Data promotion is two documented steps: `databricks fs cp -r <dir> dbfs:/Volumes/...` from the
   laptop, then a bundle-owned job running a local SQL file (`sql_task.file.path`) with
   `read_files(..., format => 'parquet')` or `COPY INTO` on the serverless warehouse.
9. CLI 1.20.0 removed the Terraform engine (direct only), added `run_as.group_name`, fixed
   secret-scope recreation, and made `apps init`/`apps validate`/`apps deploy` npm-or-pnpm aware.
10. Biggest gap: nothing on the identity side exists yet (no service principal, no federation
   policy, no CLI profile, no account-admin path confirmed), and the agents are Node, which no
   Lakeflow job task type can run.

## What we have today

- No `databricks.yml`, no `app.yaml`, no `.github/workflows/`. `package.json` has no
  `packageManager` and no `engines`; local Node is 24.16, the platform runs 22.16.
- Two client builds from one tree: `build` runs `tsc --noEmit`, `build:cauchy`
  (`VITE_BANK_PROFILE` baked in); the server is pinned with `BANK_PROFILE` by `start:cauchy`, both of which run `tsx server/server.ts`. `tsx`, `vite`, `typescript`,
  `tailwindcss`, `@tailwindcss/vite`, `@vitejs/plugin-react` and the `@fontsource/*` packages are
  all `devDependencies`.
- Data is read from `data/out/<bank>.duckdb` through `server/data/duckdb-query-service.ts`; the
  findings store is `data/out/app-state.duckdb`; reports go to `data/out/reports/`. `data/out/`,
  `*.duckdb`, `dist/`, `node_modules/`, `.env` and `.databricks/` are already in `.gitignore`.
- The model is Anthropic via `ANTHROPIC_API_KEY` in `.env`; `server/model/databricks-model.ts`
  (Foundation Model API) is written but never exercised (ACTIVE-CONTEXT OA-014).
- Target: Azure Databricks `https://adb-971256932836835.15.azuredatabricks.net`; no profile; CLI
  1.20.0; GitHub `CauchyIO/aibi-demo-app` (private, org id 230841692, repo id 1418019430,
  created 2026-10-13).
- Reference bundle `course-assistant` (AWS, Python): one `dev` target in `mode: production` with
  `root_path: /Workspace/Users/${workspace.current_user.userName}/.bundle/${bundle.name}/${bundle.target}`,
  `sync.paths` plus `sync.exclude`, `lookup` variables for the warehouse and notification
  destinations, a `schedule_pause_status` variable so a laptop deploy stays paused, and
  `.github/workflows/deploy.yml` with `DATABRICKS_AUTH_TYPE: github-oidc`, repository variables
  for host and client id, `databricks/setup-cli` pinned by commit SHA at 1.19.0, and no GitHub
  environment (its subject is therefore the branch form). Its onboarding code creates the policy
  with `a.service_principal_federation_policy.create` at account level and chooses the audience
  from the workspace's `token_federation_default_oidc_audiences`.

## What the docs say now

### Q1. The databricks.yml shape

Resource reference (`https://docs.databricks.com/aws/en/dev-tools/bundles/resources`):

- "To add an app, specify the settings to define the app, including the required
  `source_code_path`." `name`: "The name must contain only lowercase alphanumeric characters and
  hyphens." `config.env`: "A list of `name` and `value` pairs that specify app environment
  variables to set in the app runtime environment." These override variables in `app.yaml`.
  "Environment variables are not set until the app is started."
- App resource permissions: `sql_warehouse` is `CAN_USE`, `CAN_MANAGE` or `IS_OWNER`;
  `postgres` (Lakebase Autoscaling) takes `branch`, `database` and `CAN_CONNECT_AND_CREATE`;
  `secret` takes `scope`, `key` and `READ`/`WRITE`/`MANAGE`; `genie_space` takes `name`,
  `space_id` and `CAN_VIEW`/`CAN_EDIT`/`CAN_MANAGE`/`CAN_RUN`; `uc_securable` covers VOLUME
  (`READ_VOLUME`/`WRITE_VOLUME`), TABLE (`SELECT`/`MODIFY`), FUNCTION, CONNECTION, MODEL_SERVICE,
  and "Databricks automatically grants the app's service principal `USE CATALOG` and `USE SCHEMA`
  on the parent catalog and schema."
- `database_instance`: "New database instances created by the `database_instances` resource are
  now created as Lakebase Autoscaling projects." "For new Lakebase work, we recommend using the
  `postgres_projects` resource instead." "When you deploy a bundle with a database instance, the
  instance immediately starts running and is subject to pricing."
- `postgres_project` (Beta, CLI 0.287.0): "The Postgres project resource allows you to define
  Lakebase Autoscaling Postgres database projects". `postgres_catalog` (CLI 1.0.0): "Each catalog
  binds a Unity Catalog catalog to a Postgres database on a Lakebase Autoscaling branch."
  `postgres_database` (CLI 1.4.0): "Each database is created on a Lakebase Autoscaling branch."
- `schema`: "A top-level grants mapping is not supported by Declarative Automation Bundles"
  (grants live on the resource). `secret_scope` example uses `backend_type: 'AZURE_KEYVAULT'`.

Configuration reference (`https://docs.databricks.com/aws/en/dev-tools/bundles/reference`):

- `run_as.service_principal_name`: "The application ID of an active service principal. Setting
  this field requires the `servicePrincipal/user` role." `run_as.user_name`: "Non-admin users can
  only set this field to their own email." `group_name` (new in 1.20.0): "Group name of an account
  group assigned to the workspace."
- Top-level `permissions`: "Allowed top-level permission levels are `CAN_VIEW`, `CAN_MANAGE`, and
  `CAN_RUN`." Apps accept `CAN_USE` and `CAN_MANAGE` on the resource itself (Azure apps
  permissions page: "`CAN MANAGE` - Can manage app settings and permissions ... `CAN USE` - Can run
  and interact with the app").

Schema facts from `databricks bundle schema` (1.20.0): `resources.apps.<k>` has `config` (`command`,
`env` with `name`/`value`/`value_from`), `resources`, `lifecycle.started` ("deploy the resource in
started mode. Only supported for apps, clusters, and sql_warehouses"), `user_api_scopes`,
`compute_size`; `resources.jobs.<k>.tasks[*]` has no Node task type (the list is `notebook_task`,
`spark_python_task`, `python_wheel_task`, `sql_task`, `dbt_task`, `run_job_task`, `for_each_task`,
`condition_task`, `dashboard_task`, `power_bi_task`, `alert_task`, `pipeline_task`,
`spark_jar_task`, `spark_submit_task`, `gen_ai_compute_task`, `ai_runtime_task`,
`clean_rooms_notebook_task`, `python_operator_task`, `dbt_cloud_task`, `dbt_platform_task`).

AppKit's own template (`databricks/appkit`, `template/databricks.yml.tmpl`) declares one app with
`source_code_path: ./`, `lifecycle: started: true` ("Start the app automatically on deploy") and a
`default` target with `workspace.host`; its `app.yaml.tmpl` is
`command: ['<pm>', 'run', 'start']` plus `env`; its `package.json` compiles the server with
`tsdown` and starts `node ./dist/server.js` with `NODE_ENV=production`, and `tsx` is a
devDependency only used by `dev`.

The official `app_with_database` example (`knowledge_base/app_with_database/resources/*.yml`)
declares `postgres_projects` + `postgres_roles` + `postgres_databases` + `postgres_catalogs` and
binds the app with `postgres: { branch: ${resources.postgres_projects.my_project.id}/branches/production,
database: ${resources.postgres_databases.my_database.id}, permission: CAN_CONNECT_AND_CREATE }`,
with the comment "Lakebase requires a role when creating a database, and declaring it explicitly
keeps the bundle portable across users." The README requires CLI v1.4.0 or later.

The dabs skill adds: apps resource support since CLI 0.239.0; "Environment variables are defined
in `app.yaml` in the source directory, NOT in databricks.yml" (the docs now also allow
`config.env`, which overrides `app.yaml`); the platform guide warns "Never use `${var.xxx}` in
config env values — Variables are NOT resolved in config" (a skill claim, not found in the docs;
verify on the first deploy before relying on substitution inside `config.env`); app names are
at most 26 characters.

Minimal, correct YAML (checked against the 1.20.0 schema; ids and names are placeholders):

```yaml
# databricks.yml
bundle:
  name: aibi-demo-app

include:
  - resources/*.yml

sync:
  exclude:
    - data/
    - docs/
    - memory-bank/
    - tests/
    - .claude/
    - "**/*.duckdb"

variables:
  catalog:
    description: Unity Catalog catalog holding the bank's schema
  warehouse_id:
    description: The serverless SQL warehouse, resolved by display name
    lookup:
      warehouse: <WAREHOUSE DISPLAY NAME>
  genie_space_cauchy:
    description: Genie space id for Cauchy
  schedule_pause_status:
    description: PAUSED for a laptop deploy; the CI deploy passes UNPAUSED
    default: PAUSED

targets:
  acc:
    default: true
    mode: production
    workspace:
      host: https://adb-971256932836835.15.azuredatabricks.net
      root_path: /Workspace/Users/${workspace.current_user.userName}/.bundle/${bundle.name}/${bundle.target}
    variables:
      catalog: <CATALOG>
      genie_space_cauchy: <SPACE ID>
    # Optional: make every resource run as the deploy principal even when a user deploys.
    # run_as:
    #   service_principal_name: <SP APPLICATION ID>
    permissions:
      - level: CAN_MANAGE
        group_name: <CAUCHY ADMIN GROUP>
```

```yaml
# resources/apps.app.yml — two apps from one tree; app.yaml holds the shared default,
# config.command and config.env pin each bank.
resources:
  apps:
    cauchy:
      name: aibi-demo-cauchy
      description: Book Desk, Cauchy
      source_code_path: ..
      lifecycle:
        started: true
      config:
        command: ["npm", "run", "start:cauchy"]
        env:
          - name: BANK_PROFILE
            value: cauchy
          - name: DATABRICKS_WAREHOUSE_ID
            value_from: sql-warehouse
          - name: LAKEBASE_ENDPOINT
            value_from: postgres
      user_api_scopes:
        - dashboards.genie
      resources:
        - name: sql-warehouse
          sql_warehouse:
            id: ${var.warehouse_id}
            permission: CAN_USE
        - name: genie
          genie_space:
            space_id: ${var.genie_space_cauchy}
            permission: CAN_RUN
        - name: postgres
          postgres:
            branch: ${resources.postgres_projects.bookdesk.id}/branches/production
            database: ${resources.postgres_databases.findings.id}
            permission: CAN_CONNECT_AND_CREATE
        - name: model-key
          secret:
            scope: ${resources.secret_scopes.bookdesk.name}
            key: anthropic-api-key
            permission: READ
      permissions:
        - level: CAN_USE
          group_name: users
```

```yaml
# resources/lakebase.postgres.yml — after knowledge_base/app_with_database
resources:
  postgres_projects:
    bookdesk:
      project_id: aibi-demo-bookdesk
      display_name: Book Desk findings
      pg_version: 17
  postgres_roles:
    owner:
      parent: ${resources.postgres_projects.bookdesk.id}/branches/production
      role_id: bookdesk-owner
      postgres_role: bookdesk_owner
  postgres_databases:
    findings:
      parent: ${resources.postgres_projects.bookdesk.id}/branches/production
      database_id: bookdesk
      postgres_database: bookdesk
      role: ${resources.postgres_roles.owner.id}
  postgres_catalogs:
    findings_uc:
      catalog_id: aibi_demo_bookdesk
      branch: ${resources.postgres_projects.bookdesk.id}/branches/production
      postgres_database: ${resources.postgres_databases.findings.postgres_database}
  secret_scopes:
    bookdesk:
      name: aibi-demo-bookdesk
```

```yaml
# resources/data.job.yml — the daily refresh, a SQL file the bundle uploads, run on serverless
resources:
  volumes:
    landing:
      catalog_name: ${var.catalog}
      schema_name: landing
      name: parquet
      volume_type: MANAGED
  jobs:
    daily_refresh:
      name: job-aibi-demo-daily-refresh
      max_concurrent_runs: 1
      schedule:
        quartz_cron_expression: "0 30 5 * * ?"
        timezone_id: Europe/Amsterdam
        pause_status: ${var.schedule_pause_status}
      email_notifications:
        on_failure: [victor@cauchy.io]
      parameters:
        - name: catalog
          default: ${var.catalog}
      tasks:
        - task_key: load_cauchy
          sql_task:
            warehouse_id: ${var.warehouse_id}
            file:
              path: ../sql/load_cauchy.sql
```

The `sql_task.file.path` relative form is what the official `default_sql` template and the
`metric_view` example use (`file: path: ../src/orders_raw.sql`), with `parameters` referenced as
`{{catalog}}` in the SQL.

### Q2. Targets: dev on the laptop, acc on Azure

- Deployment modes (`https://docs.databricks.com/aws/en/dev-tools/bundles/deployment-modes`):
  development mode "Prepends all resources that are not deployed as files or notebooks with the
  prefix `[dev ${workspace.current_user.short_name}]`", "Pauses all schedules and triggers on
  deployed resources", "Enables concurrent runs on all deployed jobs", "Disables the deployment
  lock". Production mode: "Validates that the current Git branch is equal to the Git branch that
  is specified in the target" (if `git.branch` is set), "Databricks recommends that you use service
  principals for production deployments", and when deploying as a user it checks that
  `artifact_path`/`file_path`/`root_path`/`state_path` are not overridden to a specific user and
  "validates that `run_as` and `permissions` mappings are specified". The Azure apps CI page states
  it directly: "Production-mode validation requires both fields unless `run_as` is set to a
  service principal." The CLI printed the same on the probe: "target with 'mode: production'
  should set 'workspace.root_path' to make sure only one copy is deployed".
- `presets` ("presets override the default mode behavior, and settings of individual resources
  override the presets"): `name_prefix`, `pipelines_development`, `trigger_pause_status`
  (`PAUSED`/`UNPAUSED`), `jobs_max_concurrent_runs`, `source_linked_deployment`, `tags`,
  `artifacts_dynamic_version`. There is no presync/postsync; the only hooks are top-level
  `scripts` ("The scripts that can be run using `bundle run`") and `experimental.scripts` (a map
  of commands; the CLI binary carries `preinit`, `postinit`, `prebuild`, `postbuild` keys, but the
  settings page does not document them, so treat them as undocumented).
- `workspace.host`: the settings page says "Databricks recommends that you use the `host` mapping
  instead of the `default` mapping wherever possible" and "If multiple profiles with a matching
  `host` field exist, then you must use the `--profile` option on bundle commands". The schema
  allows `workspace.profile`, `auth_type`, `azure_*` fields.
- Is a target with no host legal? Yes syntactically, but it is not a laptop-only target: run
  offline with no credentials, `databricks bundle validate -t dev` on a host-less target fails
  with "default auth: cannot configure default credentials" (probe, 2026-10-19). A host-less target
  just inherits the host from the environment or profile. The `databricks_app` example ships
  exactly that: `workspace.host` commented out and one `dev` target in development mode.
- Conclusion: the laptop needs no target of its own. Define `acc` (production, host, root_path,
  permissions, optionally `run_as`) and, if a personal copy is useful for rehearsal, `sandbox`
  (`mode: development`, same host) whose names are prefixed and whose schedule is paused.

### Q3. Sync and the app source

- Configuration reference, `sync`: patterns are "Based on any list of file and path globs in a
  `.gitignore` file in the bundle's root"; "The syntax for `include` and `exclude` file and path
  patterns follow standard `.gitignore` pattern syntax"; `paths` are "The local folder paths, which
  can be outside the bundle root, to synchronize to the workspace when the bundle is deployed."
  So `node_modules/`, `dist/`, `data/out/`, `*.duckdb` and `.env` are already excluded by our
  `.gitignore`; `sync.exclude` is for what git tracks but the app should not carry (`data/` source,
  `docs/`, `memory-bank/`, `tests/`, `.claude/`).
- `source_code_path` is relative to the file that declares it (the dabs skill: "When source code is
  in project root (not src/app), use `source_code_path: ..` in the resource file"; the Azure CI
  page: "Replace `./app` with the path to your app's source code relative to `databricks.yml`").
  The synced tree lands under `${workspace.file_path}` and the app deploys from there.
- The platform builds, it does not take an artifact (Azure deploy page, "Deployment logic"):
  "During deployment, the build process checks for a `package.json` file at the root of your app
  directory to determine whether Node.js is used." "Install Node.js dependencies. If
  `pnpm-lock.yaml` is present, run `pnpm install --frozen-lockfile`; otherwise, run `npm install`."
  "Run the `build` script if one is defined in `package.json` (`npm run build` or `pnpm run
  build`)." "Run the command specified in `app.yaml`. For `npm` apps, if no command is specified,
  Azure Databricks runs `npm run start`."
- Dependencies page: "List all packages required for the build step under `dependencies`, not
  `devDependencies`. If you set `NODE_ENV=production` in your environment variables, the deployment
  process skips installing `devDependencies`." Environment page: "Node.js version 22.16" and "No
  Node.js libraries are pre-installed in the Databricks Apps environment."
- Deploy page on exclusions for the `sync` workflow: "To exclude specific files or directories
  from syncing, add them to a `.gitignore` file in your local app directory. Common files to
  exclude are `node_modules/`, `.env`, `__pycache__/`, `.DS_Store`, and any large data files or
  build artifacts." The apps skill records a per-file cap: "`File is larger than 10485760 bytes`".
- Git source is the documented alternative (Azure CI page): "Use `git_source` so that deployments
  pull code directly from your Git repository instead of uploading files to the workspace", which
  needs a Git credential on the app's service principal for a private repo.
- Starting: "`databricks bundle deploy` uploads source code and updates resources, but it doesn't
  restart the app process. If you skip the final `databricks bundle run` step, the deploy passes in
  CI while the app keeps serving the previous code." AppKit sets `lifecycle.started: true`, which
  the platform guide says starts the app on a bare `bundle deploy`; `bundle run` is still the
  documented restart.

### Q4. CI from GitHub Actions to Azure Databricks with OIDC

Azure pages `.../dev-tools/auth/provider-github`, `.../dev-tools/auth/oauth-federation-policy`,
`.../dev-tools/databricks-apps/cicd-github-actions`:

- Where: "Account admins can configure workload identity federation using a service principal
  federation policy." "A service principal federation policy is associated with a service
  principal in your Azure Databricks account". UI: "As an account admin, sign in to the Azure
  Databricks account console at `https://accounts.azuredatabricks.net`", User management, Service
  principals, Credentials & secrets, Federation policies. There is no workspace-level variant; the
  other kind, an account federation policy, is for human users of a company IdP and is not this.
- CLI: `databricks auth login --host ${ACCOUNT_CONSOLE_URL} --account-id ${ACCOUNT_ID}` as an
  account admin, find the numeric id with `databricks account service-principals list --filter
  'applicationId eq "<app id>"'`, then
  `databricks account service-principal-federation-policy create <NUMERIC ID> --json '{"oidc_policy":
  {"issuer": "https://token.actions.githubusercontent.com", "audiences": [...], "subject": "..."}}'`.
  "You can't use the Databricks CLI in the Azure Databricks workspace web terminal to create a
  federation policy." Maximum 20 policies per service principal.
- Subject: "Entity type: ... Databricks recommends using **Environment**". "Azure Databricks
  matches the **Subject** against the token's `sub` claim exactly, and GitHub's `sub` format
  depends on when the repository was created. Repositories created, renamed, or transferred on or
  after July 15, 2026 include numeric organization and repository IDs, such as
  `repo:octo-org@123456/octo-repo@456789:environment:prod`." This repo was created 2026-10-13, so
  with a GitHub environment `acc` the subject is
  `repo:CauchyIO@230841692/aibi-demo-app@1418019430:environment:acc` (ids from the GitHub API
  today; re-read them if the repo is renamed or transferred).
- Audience: "Databricks recommends setting this to your Azure Databricks account ID. If omitted,
  the account ID is used by default." The CLI 1.20.0 binary logs "Resolved token_audience from host
  metadata token_federation_default_oidc_audiences" and honours `DATABRICKS_TOKEN_AUDIENCE`; the
  sibling repo documents that a workspace-host sign-in sends the workspace's published audience and
  that "the account id ... is not accepted" for it. Either put both values in `audiences`, or set
  `DATABRICKS_TOKEN_AUDIENCE` in the workflow to the value in the policy. Verify with
  `databricks current-user me` as the first workflow step, as the sibling does.
- Workflow (Azure apps CI page, quoted): `permissions: id-token: write # required for OIDC
  federation`, `environment: prod`, `env: DATABRICKS_AUTH_TYPE: github-oidc`, `DATABRICKS_HOST:
  ${{ vars.DATABRICKS_HOST }}`, `DATABRICKS_CLIENT_ID: ${{ vars.DATABRICKS_CLIENT_ID }}`, steps
  `actions/checkout@v4`, `databricks/setup-cli@main`, `databricks bundle validate --target prod`,
  `databricks bundle deploy --target prod`, `databricks bundle run my_app --target prod`, then a
  poll of `databricks apps get "$APP_NAME" --output json | jq -r '.app_status.state'` until
  `RUNNING`. "Neither value is a credential. ... You don't need a client secret." "Start with
  `workflow_dispatch` so the first deployment is manual." Pin `setup-cli` by SHA at 1.20.0 as the
  sibling pins 1.19.0; the generic CI page shows `databricks/setup-cli@v0.9.0 # Pin to a specific
  version`.
- Existing app of the same name: "Bind your bundle to the existing app instead of recreating it.
  `databricks bundle deployment bind my_app <existing-app-name> --target prod --auto-approve`".
- What the service principal needs. Apps: "Grant the service principal `CAN MANAGE` permission on
  the app, or workspace permission to create apps if the app doesn't exist yet" and "Any user in a
  workspace can create Databricks Apps, similar to other serverless products" (so: a member of the
  workspace). Jobs: it creates and owns its own job; `run_as` to another identity would need the
  `servicePrincipal/user` role. Lakebase: "Workspace users: CAN CREATE (can view and create
  projects)" by default; "Only users with **CAN MANAGE** permission on the Lakebase project can
  delete it." Data: `CAN_USE` on the warehouse (the bundle grants it to the app's own principal,
  not to the deployer), `USE CATALOG`/`USE SCHEMA`/`CREATE TABLE`/`CREATE VOLUME` on the demo
  catalog for the deployer and the job, `READ VOLUME` on the landing volume. The app's own service
  principal is separate from the deploy principal and gets its grants from the `resources` list
  and `uc_securable` entries.
- Reference (sibling): the deploy principal is also the identity everything runs as (no `run_as`),
  and `root_path` under `${workspace.current_user.userName}` makes that principal's deployment the
  one copy.

### Q5. First-time setup on the laptop

- Core skill: "`databricks auth login --host <workspace-url> --profile <profile-name>`", "The
  `--profile` parameter is REQUIRED for the authentication to be saved properly", "ALWAYS ASK THE
  USER for their preferred profile name", "NEVER use the profile name `DEFAULT`". CLI 1.20.0 help:
  "This command authenticates via OAuth in the browser and saves the result to a configuration
  profile (in ~/.databrickscfg by default). Other Databricks CLI commands and SDKs can use this
  profile via the --profile flag." Tokens are U2M OAuth, refreshed by the CLI.
- `bundle` commands carry `-p, --profile string   ~/.databrickscfg profile` and `-t, --target` as
  global flags (help, 1.20.0), so `databricks bundle validate -t acc --profile <name>`,
  `databricks bundle deploy -t acc --profile <name>` and `databricks bundle run cauchy -t acc --profile
  <name>` are the documented local path; the settings page requires `--profile` whenever two
  profiles share a host. `workspace.profile` in YAML would pick a profile for the user, which
  CLAUDE.md forbids; leave it out.
- A laptop deploy of the `acc` target in production mode must satisfy the user-deploy checks
  (root_path, run_as, permissions) or the CLI refuses; the YAML above does. Keep
  `schedule_pause_status` at `PAUSED` for a laptop deploy, as the sibling does.
- `databricks apps deploy` run inside a project directory with `databricks.yml` is the AppKit
  convenience: "1. Validates the project (build, typecheck, lint for Node.js projects) 2. Deploys
  the project to the workspace 3. Runs the app" and accepts `--target` and `--profile`. With two
  app resources, `bundle deploy` plus `bundle run <key>` per app is the unambiguous form.
- The probe showed Azure CLI credentials already reach the acc workspace (unified auth falls
  through to `azure-cli`). Do not rely on it; it bypasses the profile rule and is not what CI uses.

### Q6. Data promotion: local Parquet into Unity Catalog tables

- Upload: CLI reference, "`databricks fs cp SOURCE_PATH TARGET_PATH [flags]`", `-r, --recursive`
  "Recursively copy files within a directory", `--overwrite`; "`fs` commands require volume paths
  to begin with `dbfs:/Volumes`"; example "`databricks fs cp /Users/<username>/squirrel-data
  dbfs:/Volumes/main/default/my-volume/squirrels -r`". Volumes page: only the UI has a limit
  ("when you upload files to a volume through the Databricks UI, there's a 5 GB file size limit").
- Create tables: Parquet page, "`SELECT * FROM read_files('/Volumes/<catalog>/<schema>/<volume>/
  reviews_parquet', format => 'parquet')`" and "Specify a schema when reading Parquet files to avoid
  the overhead of schema inference"; wrap it in `CREATE OR REPLACE TABLE ... AS SELECT`. COPY INTO
  page: "files in the source location that have already been loaded are skipped on subsequent
  runs", "This SQL statement is idempotent", the table is created first (`CREATE TABLE IF NOT
  EXISTS`, optionally schemaless with `COPY_OPTIONS ('mergeSchema' = 'true')`), and "For a more
  scalable and robust file ingestion experience, Databricks recommends that SQL users use
  streaming tables." For a full-replace demo dataset, CTAS from `read_files` is the simpler of the
  two; COPY INTO suits an append-only refresh.
- Can the bundle own it? The upload is laptop-to-workspace, so it stays a CLI step; it can be
  declared as a top-level `scripts:` entry and run with `databricks bundle run <script> -t acc
  --profile <name>`, which executes "in the same authentication context as the bundle" (help). The
  volume, the schemas and the load job are bundle resources: `resources.volumes` (grants, not
  permissions), `resources.schemas`, and a job whose `sql_task.file.path` points at a local SQL
  file the bundle uploads (the `default_sql` template pattern), on `warehouse_id`, where the schema
  notes "Recommended to use with serverless or pro SQL warehouses." `docs/migration.md` step 1
  already describes the CTAS; the SQL file in the bundle is where it should live.

### Q7. CLI 1.20.0 release notes (published 7 Oct)

- "Terraform deployment engine removed. Setting `bundle.engine` or `DATABRICKS_BUNDLE_ENGINE` to
  terraform now errors ... To keep deploying with Terraform, use CLI v1.19.x." Reference:
  "In versions 1.20.0 and above, only `direct` is valid." A new bundle is unaffected; the sibling
  (deployed with 1.19.0) migrates state on its first 1.20.0 deploy.
- Apps: `apps init --auth-mode` and `--set <plugin>.<resourceKey>.authMode=obo|sp|both`; `apps
  init --package-manager <npm|pnpm>`; `apps validate` and `apps deploy` "select npm or pnpm from
  `packageManager` declarations and lockfiles"; `apps init` now fails on missing resource values.
- Bundles: `run_as.group_name` for jobs and pipelines; fix for "recreating a secret scope that was
  deleted outside the bundle"; `bundle.terraform` deprecated; `bundle run` sends the per-update
  `development` flag for pipelines in development-mode targets.
- Lakebase: nothing in 1.20.0. `postgres_*` resources arrived in 0.287.0 (projects, branches,
  endpoints), 1.0.0 (catalogs) and 1.4.0 (databases); the lakebase skill says the legacy
  `synced_database_tables` resource "fails on current Lakebase. Do not use". Also: "Warns when the
  CLI binary was built more than six months ago."

## Gaps and recommended changes (ranked)

1. **Identity on Azure does not exist yet.** Needed before any CI run: a Databricks-managed service
   principal in the account console, assigned to the acc workspace; its federation policy with
   issuer `https://token.actions.githubusercontent.com`, subject
   `repo:CauchyIO@230841692/aibi-demo-app@1418019430:environment:acc`, and an agreed audience; a
   GitHub environment `acc` holding `DATABRICKS_HOST` and `DATABRICKS_CLIENT_ID` as variables.
   Someone with account-admin rights on the Azure Databricks account must do the policy step.
2. **Region check for Lakebase.** The Azure region table lists Lakebase Autoscaling for
   `westeurope` and `northeurope` but not `francecentral`, `germanywestcentral` or
   `swedencentral` (the manage-projects page lists France Central and Germany West Central, so the
   two pages disagree). Confirm the acc workspace region before putting `postgres_projects` in the
   bundle.
3. **Build and start shape.** Move `vite`, `typescript`, `tailwindcss`, `@tailwindcss/vite`,
   `@vitejs/plugin-react`, `@fontsource/*` and either `tsx` or a server bundler into
   `dependencies` (or compile the server to `dist/server.js` as the AppKit template does and start
   it with `node`); add `packageManager` or keep npm with `package-lock.json`; keep Node 22
   compatibility in mind (local is 24).
4. **Two apps, one tree.** Use `config.command` + `config.env` per app resource with a shared
   `app.yaml` default; `BANK_PROFILE` already pins the server. Confirm on the first deploy whether
   `${var.*}` substitutes inside `config.env` (the skill says it does not).
5. **Agents cannot run as a Node job.** No Lakeflow task type runs Node (schema list). Options:
   keep the in-process scheduler inside each app; port the agent CLI to a Python wheel task
   (`python_wheel_task` with `environment_key` on serverless); or have a serverless notebook task
   call an app endpoint. Decide before writing `resources/agents.job.yml`.
6. **"Daily refresh + email".** A job can email on `on_success`/`on_failure` only; a digest with
   content needs a notification destination or an alert (the sibling's `alerts.alert.yml` pattern)
   or a Python task that renders and sends. Decide what the email carries.
7. **Lakebase resources.** Use `postgres_projects` + `postgres_roles` + `postgres_databases` +
   `postgres_catalogs` and the app `postgres` resource with `LAKEBASE_ENDPOINT` via `value_from`
   (AppKit `lakebase()` plugin); not `database_instances`, not `synced_database_tables`.
8. **Model credential.** Either a `secret_scopes` resource plus the app `secret` resource for the
   Anthropic key, or finish OA-014 and bind a `serving_endpoint` resource (`CAN_QUERY`) so no key
   is needed. The latter removes the only secret in the design.
9. **Sync hygiene.** Add the `sync.exclude` block (data/, docs/, memory-bank/, tests/, .claude/,
   `**/*.duckdb`); `.gitignore` already covers node_modules, dist, data/out, .env.
10. **Workflow details.** Pin `databricks/setup-cli` by SHA at 1.20.0, add `concurrency`,
    `timeout-minutes`, `databricks current-user me` first, `bundle run` for the app after deploy,
    and the RUNNING poll; start with `workflow_dispatch`, later `push: branches: [main]`.
11. **Docs drift.** `memory-bank/SYSTEM-PATTERNS.md` says CLI ≥ 0.294.0 and `databricks apps
    deploy`; once the bundle exists, record CLI 1.20.0, the bundle, the target name and the
    promotion path there (not part of this note).

## Open questions for Victor

1. Profile name for the acc workspace (I will not pick one), and whether laptop deploys to `acc`
   are allowed at all or CI-only after the first bind.

    Victor, 2026-10-19: the profile is `aibi-acc` (ACTIVE-CONTEXT OA-002); whether laptop deploys to acc stay allowed after the first bind is OA-022.

2. Who is account admin on the Azure Databricks account (`accounts.azuredatabricks.net`), and the
   service principal's name (NAMING.md style, e.g. `sp-deploy-aibi-demo`).

    Open action: OA-022 (CI identity to acc).

3. Audience in the federation policy: account id (docs default) or the workspace's published
   audience (sibling's choice), or both.

    Open action: OA-022 (CI identity to acc).

4. GitHub environment name (`acc`?) and whether to require reviewers on it.

    Open action: OA-022 (CI identity to acc).

5. Region of the acc workspace (for Lakebase), the catalog and schema names, the warehouse display
   name (for the `lookup`), and whether the Genie spaces exist yet (ids are variables).

    Victor, 2026-10-19: catalogs `book_desk_cauchy`, each with a `secrets` schema; warehouse `_XXS_SQL_WAREHOUSE` (id `13ee27ac339ceda7`); no Genie space yet (CAU-2159, CAU-2160); the region is OA-023.

6. `run_as`: deployer identity only (sibling pattern) or an explicit service principal for the
   jobs even when a user deploys.

    Open action: OA-024 (`run_as` and the Postgres role).

7. Agents on Databricks: in-app scheduler, Python port, or notebook-calls-app. Email: what the
   daily mail carries and to whom.

    Victor, 2026-10-19: the agents are Python Databricks agents (MLflow `ResponsesAgent` interface) and the jobs are Python; the mail goes through Microsoft Graph from `bookdesk@cauchy.io`; what it carries and to whom is OA-019.

8. Keep the Anthropic key (secret scope) or move to a Foundation Model endpoint before promotion.

    Victor, 2026-10-19: keep the Anthropic key, as the Unity Catalog secret `book_desk_<bank>.secrets.anthropic_api_key`, not a secret scope; a Foundation Model endpoint is a later switch behind the same seam.

## Sources

- Databricks docs, bundles: `https://docs.databricks.com/aws/en/dev-tools/bundles/resources`,
  `.../bundles/reference`, `.../bundles/settings`, `.../bundles/deployment-modes`,
  `.../bundles/variables`, `.../bundles/job-task-types`, `.../bundles/apps-tutorial`,
  `https://docs.databricks.com/aws/en/dev-tools/ci-cd/github`.
- Azure Databricks docs: `https://learn.microsoft.com/en-us/azure/databricks/dev-tools/auth/provider-github`,
  `.../dev-tools/auth/oauth-federation-policy`,
  `.../dev-tools/databricks-apps/cicd-github-actions`, `.../dev-tools/databricks-apps/deploy`,
  `.../dev-tools/databricks-apps/dependencies`, `.../dev-tools/databricks-apps/system-env`,
  `.../dev-tools/databricks-apps/permissions`, `.../dev-tools/databricks-apps/`,
  `.../oltp/projects/manage-projects`, `.../oltp/projects/get-started`,
  `.../oltp/projects/databricks-apps`, `.../resources/feature-region-support`.
- Data: `https://docs.databricks.com/aws/en/query/formats/parquet`,
  `https://docs.databricks.com/aws/en/volumes/volume-files`,
  `https://docs.databricks.com/aws/en/ingestion/cloud-object-storage/copy-into/`,
  `https://docs.databricks.com/aws/en/dev-tools/cli/reference/fs-commands`.
- CLI: `https://github.com/databricks/cli/releases/tag/v1.20.0`; local `databricks --version`,
  `bundle --help`, `bundle deploy --help`, `bundle run --help`, `bundle sync --help`,
  `bundle schema`, `auth login --help`, `apps deploy --help`, `apps validate --help`,
  `apps init --help`; `strings` of the binary for `DATABRICKS_TOKEN_AUDIENCE`,
  `DATABRICKS_OIDC_TOKEN_ENV`, `DATABRICKS_OIDC_TOKEN_FILEPATH`, `github-oidc`,
  `github-oidc-azure`, `azure-devops-oidc`.
- Examples: `https://github.com/databricks/bundle-examples` (`knowledge_base/app_with_database`,
  `knowledge_base/databricks_app`, `knowledge_base/serverless_job`, `knowledge_base/target_includes`,
  `knowledge_base/metric_view`, `default_sql/resources/default_sql_sql.job.yml`);
  `https://github.com/databricks/appkit` (`template/databricks.yml.tmpl`, `template/app.yaml.tmpl`,
  `template/package.json`, `template/_gitignore`).
- Skills (plugin `databricks` 0.2.20): `databricks-dabs` (SKILL.md, references/bundle-structure.md,
  deploy-and-run.md, resource-permissions.md), `databricks-apps` (SKILL.md,
  references/platform-guide.md, other-frameworks.md, appkit/lakebase.md), `databricks-lakebase`
  (SKILL.md, references/synced-tables.md), `databricks-core` (SKILL.md, databricks-cli-auth.md).
- Sibling repo `/Users/victorkuznetsov/Repos/course-assistant`: `databricks.yml`,
  `resources/monitoring.job.yml`, `.github/workflows/deploy.yml`,
  `src/course_assistant/onboarding/principals.py`, `docs/TECHNICAL-DESIGN.md`.
- GitHub API: `CauchyIO/aibi-demo-app` created 2026-10-13, org id 230841692, repo id 1418019430.
