# Target repository layout for aibi-demo-app

Superseded on the tree by CAU-2158: the layout as built is `docs/stories/CAU-2158.md` § Target tree, as built and `docs/TECHNICAL-DESIGN.md` § Repository layout; the paths below are those of 2026-10-19.

Research note, 2026-10-19. Proposes the tree that satisfies two sources at once: the Cauchy repo
conventions as `course-assistant` practises them, and what Databricks Apps requires of a Node app
deployed as a bundle, as the six notes beside this file established. Nothing in the repo was
changed except the creation of this file. Every path below was checked against the working tree on
branch `victor/feat-synthetic-data-generator` at `a6ab4c8`; "MOVED" and "UNCHANGED" name real files.

| | |
|---|---|
| Status | Proposal, not yet applied |
| Date | 2026-10-19 |
| Author | Victor Kuznetsov (research run by Claude Code) |
| Sources | `/Users/victorkuznetsov/Repos/course-assistant` (`CLAUDE.md`, `docs/`, `.claude/`, `databricks.yml`, `resources/`, `.github/workflows/`, `pyproject.toml`, `.pre-commit-config.yaml`); this repo's `CLAUDE.md`, `memory-bank/`, `package.json`, `client/`, `server/`, `shared/`, `config/queries/`, `data/`, `docs/`, `scripts/`, `tests/`; the six notes under `docs/research/` |
| Decides | Where files go. Not: whether the server becomes AppKit `createApp()`, which model endpoint is used, or how the agents are scheduled; those stay open questions and the tree holds either answer |

## 1. Summary

1. The repository root stays the Node app and becomes the bundle root: `databricks.yml`, one shared `app.yaml`, `resources/*.yml` one file per bundle resource, as `course-assistant` lays its bundle out and as the AppKit template does.
2. Two apps, `book-desk-cauchy`, are two `apps` resources with `source_code_path: ..` from `resources/`, each pinning its bank with `config.env`; the tree is built once per app by the platform, so there is one `build`, one `start`, one `client/dist`.
3. The TypeScript app keeps `client/`, `server/`, `shared/`, `config/queries/`; the only structural change inside it is a `server/state/` seam (DuckDB locally, Lakebase deployed) and the tests regrouped to mirror `server/` and `client/`.
4. Python lives in two self-contained projects, never at the root: `data/` (the generator, unchanged) and a new `jobs/` (the scheduled agents, Graph mail, their thin `src/tasks/` files), because a serverless job cannot run Node and a root `pyproject.toml` would be picked up by the app build.
5. `docs/` takes the `course-assistant` set: `DESIGN.md` (today's `demo-scenario.md`), `TECHNICAL-DESIGN.md` (absorbing `migration.md` and the "as built" table of `SYSTEM-PATTERNS.md`), `ROADMAP.md`, `RUNBOOK.md`, `DEMO-SCRIPT.md`, `figures/`, `stories/` with `TEMPLATE.md`, and `research/` for these notes.
6. `.claude/` gains `agents/story-developer.md` and `story-reviewer.md`, and `reviews/` takes the expert-panel and screen reviews now under `docs/reviews/`, since they are Cauchy-internal like the sibling's design audits.
7. `.github/workflows/ci.yml` and `deploy.yml` arrive with the bundle; deploy signs in by GitHub OIDC and runs `bundle validate`, `bundle deploy`, then `bundle run` for each app.
8. `data/out/`, `client/dist/`, `dist/`, `.env`, `.databricks/`, `.claude/temp/` stay out of git; `sync.exclude` keeps `data/src`, `data/tests`, `docs/`, `memory-bank/`, `tests/`, `.claude/` out of the workspace upload.
9. The three hardest conflicts are logic-in-Python versus a TypeScript app (the agent rules exist in `server/agents/registry.ts` and the job needs them in Python, or must call the app), one `app.yaml` for two apps (resolved by `config.env` in the bundle and a server that refuses to start unpinned in production), and `devDependencies` versus the platform build (build-time packages move to `dependencies`; `NODE_ENV=production` is set only in `start`).
10. Thirteen migration commits, in the order of § 6; the first five change nothing a prospect sees.

## 2. What course-assistant does and why

One line per convention, with the file that holds it in `/Users/victorkuznetsov/Repos/course-assistant`.

| Convention | Why | Where |
|---|---|---|
| `CLAUDE.md` with a Confidence Threshold as a five-item cited checklist, a Repo Layout table, a "Where to find what" routing table and Working rules quoting Victor's decisions with dates | An agent reads one file and knows where everything is and which rules bind; a quoted decision is evidence, a paraphrase is not | `CLAUDE.md` |
| `memory-bank/` holds the outline only (brief, system patterns, active context with open actions `OA-nnn` and a review trace, one row per story); the detail lives in the design | Two places for one fact drift; the memory bank points, the design explains | `memory-bank/SYSTEM-PATTERNS.md` header: "The detail ... are in `docs/TECHNICAL-DESIGN.md`, which wins" |
| `docs/TECHNICAL-DESIGN.md` is the source of truth: Status cell names the revision, § Repository layout holds the full tree, § Change log takes one line per change | One document to cite from a slice; a change is a dated line, not a rewritten paragraph | `docs/TECHNICAL-DESIGN.md` § Repository layout, § Change log |
| `docs/DESIGN.md` is the solution overview that points to the technical design for every detail | A reader who wants the shape, not the SDK calls | `docs/DESIGN.md` Status cell |
| `docs/ROADMAP.md` lists the tasks, one Linear story each, with size, dependencies and phase | The plan is readable without Linear; Linear holds the state | `docs/ROADMAP.md` § Tasks |
| `docs/RUNBOOK.md` says what people do: daily, per alert, setup, teardown, the checklist before sharing | Operations are written down, with the command that was run and its date | `docs/RUNBOOK.md` |
| Every `docs/*.md` has a metadata table (Status, Date, Author, Sources) and a `## Summary`; a rendered `.html` sits next to it, generated by `/cauchy:docs-md-to-html`, never hand-edited | The same Markdown becomes the Cauchy page; the render command is recorded at the end of the file | `docs/DESIGN.md`, `docs/DESIGN.html`, `CLAUDE.md` § Repo Layout row `docs/` |
| `docs/figures/` holds the diagram fragments the pages embed; `.claude/skills/draw-figures/` holds the scripts that draw them | A figure is regenerated from code after a design change, never patched | `.claude/skills/draw-figures/SKILL.md` |
| `docs/stories/CAU-<n>.md`, one slice per Linear story from `TEMPLATE.md`: Goal, Acceptance, Requirements served, Design sections (named, not quoted), File plan, Test plan, Functional concerns, Open questions, Live evidence | The implementation is written from the slice; the slice answers the five confidence items | `docs/stories/TEMPLATE.md` |
| `.claude/agents/story-developer.md` implements one story end to end in a worktree; `story-reviewer.md` is the read-only reviewer it runs in the review loop (implementation, review, fix, review of the fix only; advisory never buys a round; three rounds then Victor) | One story per agent, independent review, a stopping rule | `.claude/agents/story-developer.md`, `story-reviewer.md`, `CLAUDE.md` § Working rules |
| `.claude/reviews/` keeps the design reviews and audits; `.claude/explainers/` the standalone HTML explainers; `.claude/temp/` is git-ignored scratch; the whole of `.claude/` is Cauchy-internal and stripped before the repo is shared | Internal reasoning is kept, but out of the product's `docs/` | `docs/TECHNICAL-DESIGN.md` § Repository layout tree, `.gitignore` |
| `.claude/project-config.json` is the only place the tracker and repo identity live; `.claude/settings.json` pins the `cauchy` plugin | No agent hardcodes a team key | `.claude/project-config.json` |
| Logic in modules named for their concern, execution in thin task files (`src/tasks/*.py`, about ten lines: `sys.path`, the config, one call); SQL beside the module that runs it | A job task is a name in a DAG, not a place for logic; a module is testable without the platform | `CLAUDE.md` § Working rules, `src/tasks/`, `src/course_assistant/monitoring/*.sql` |
| `tests/` mirrors the tree under test; `--import-mode=importlib`, no `__init__.py` under tests, `unit` and `integration` markers, unit is the default | A test is found next to the name of what it tests; CI runs unit only | `pyproject.toml` `[tool.pytest.ini_options]`, `tests/` |
| `scripts/` holds what is run by hand: once-per-workspace setup (`setup_cohort.py`, idempotent, parts in order), probes, synthetic data, evals | Nothing is done in a console that a script could do again | `scripts/setup_cohort.py`, `CLAUDE.md` § Repo Layout row `scripts/` |
| Exact runtime pins, floor-and-next-major dev pins, versions taken from the latest serverless environment for code that runs on Databricks | Reproducible, and the job's environment matches the laptop | `pyproject.toml`, `CLAUDE.md` § Working rules "Package versions" |
| `databricks.yml` at the repository root, `include: resources/*.yml`, one file per resource named `<name>.<type>.yml`, `sync.paths`/`exclude` so only what runs reaches the workspace, variables with `lookup` by display name, one target in `mode: production` with `root_path` under the deploying identity | The bundle templates' own layout; a production-mode target refuses a careless deploy | `databricks.yml`, `resources/monitoring.job.yml`, `resources/gateway.model_services.yml` |
| A `schedule_pause_status` variable defaulting to `PAUSED`; only the CI deploy passes `UNPAUSED` | A laptop deploy never runs on the schedule | `databricks.yml` variables, `.github/workflows/deploy.yml` |
| `.github/workflows/ci.yml` (lock-frozen install, pre-commit with `SKIP: no-commit-to-branch`, unit tests; `bundle validate` on main by OIDC) and `deploy.yml` (OIDC as a service principal, `bundle validate`, `bundle deploy`, actions pinned by SHA, no secrets, `workflow_dispatch` first) | Deploys are reproducible and credential-free | `.github/workflows/ci.yml`, `deploy.yml` |
| Secrets are Unity Catalog secrets in a schema of their own (`course_ops.secrets`), written once by the setup script from an environment variable, granted per secret with `READ SECRET` | The value is never in a bundle variable, never printed | `scripts/setup_cohort.py` `ensure_uc_secret`, `docs/TECHNICAL-DESIGN.md` row "Secrets in their own schema" |
| Model calls go through named Unity Gateway model services in the bundle (`<catalog>.gateway.<name>`), grants written there and nowhere else | Budget, rate limit and inference log are the repo's; the model behind the name can change | `resources/gateway.model_services.yml` |
| `.pre-commit-config.yaml` is the Cauchy baseline plus ruff and mypy; mypy runs in the locked environment, not its own | One source of versions | `.pre-commit-config.yaml` |
| Non-UC resource names `<type>-<purpose>-<owner>` in kebab-case, UC names in snake_case, nothing carries the cohort | Names are predictable and short enough for every system's limit | `CLAUDE.md` § Working rules "Names" |

## 3. What Databricks Apps requires

One line per requirement, with the note that established it and the page it cites.

| Requirement | Note | Source |
|---|---|---|
| A root `package.json` makes the platform install (`npm install`, or pnpm with a frozen lockfile), run the `build` script if present, then the `app.yaml` command (`npm run start` when absent); the platform builds, it does not take an artifact, and `dist` is never committed | `databricks-apps-node.md` § Q4, `dabs-promotion.md` § Q3 | https://docs.databricks.com/aws/en/dev-tools/databricks-apps/deploy |
| Build-time packages belong in `dependencies`; with `NODE_ENV=production` in the environment the install skips `devDependencies` | `dabs-promotion.md` Summary 2, § Q3 | https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/dependencies |
| Runtime is Node 22.16 on Ubuntu 22.04, nothing pre-installed, 6 GB / 2 vCPU by default; only `DATABRICKS_APP_PORT` is routable; the file system is ephemeral; files over 10 MB cannot be uploaded; the proxy cuts a request at 120 s; the app must start within 10 minutes | `databricks-apps-node.md` Summary 3, § Q6, § Q7 | https://docs.databricks.com/aws/en/dev-tools/databricks-apps/system-env, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/app-development |
| `app.yaml` holds `command` (not run in a shell; only `DATABRICKS_APP_PORT` substituted) and `env` entries with `value` or `valueFrom: <resource key>`; the bundle's `config.command` and `config.env` override it per app | `databricks-apps-node.md` § Q1, § Q4; `dabs-promotion.md` § Q1 | https://docs.databricks.com/aws/en/dev-tools/databricks-apps/app-runtime, https://docs.databricks.com/aws/en/dev-tools/bundles/resources |
| A bundle may declare several `apps`; each has `source_code_path` (relative to the declaring file), `config`, `resources`, `user_api_scopes`, `permissions`, `lifecycle.started`; two apps sharing one path is allowed by the schema and undocumented, so the first `bundle validate` settles it | `databricks-apps-node.md` § Q4 and Open question 1; `dabs-promotion.md` § Q1 | https://docs.databricks.com/aws/en/dev-tools/bundles/resources |
| `bundle deploy` uploads and updates but does not restart the app; CI runs `bundle validate`, `bundle deploy`, then `bundle run <app>` per app, signed in by GitHub OIDC with `DATABRICKS_AUTH_TYPE=github-oidc`, `DATABRICKS_HOST` and `DATABRICKS_CLIENT_ID` as repository variables, `id-token: write` | `dabs-promotion.md` Summary 4, § Q4 | https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/cicd-github-actions |
| The sync honours `.gitignore` patterns and `sync.exclude`; `node_modules/`, `dist/`, `.env` and large data must not be uploaded | `dabs-promotion.md` § Q3 | https://docs.databricks.com/aws/en/dev-tools/bundles/settings |
| A production-mode target set by a user needs `workspace.root_path` (and `run_as` or `permissions`); there is no laptop-only target, because `bundle validate` needs workspace credentials even with no host | `dabs-promotion.md` Summary 3, § Q2 | https://docs.databricks.com/aws/en/dev-tools/bundles/deployment-modes |
| App resources are bound in the bundle and surface as environment variables: `sql_warehouse` (`DATABRICKS_WAREHOUSE_ID`), `genie_space`, `serving_endpoint`, `postgres` (`PGHOST`, `PGDATABASE`, `PGUSER`, no password; `LAKEBASE_ENDPOINT` via `valueFrom: postgres`), `secret` (scope and key only), `uc_securable` for volumes and tables; the app authenticates as its service principal with injected `DATABRICKS_CLIENT_ID`/`SECRET` | `databricks-apps-node.md` § Q2, § Q8; `lakebase.md` § 3 | https://docs.databricks.com/aws/en/dev-tools/databricks-apps/resources, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/environment-variables, https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/lakebase |
| Lakebase in a bundle means `postgres_projects`, `postgres_roles`, `postgres_databases`, optionally `postgres_catalogs`; `database_instances` is legacy; the app's service principal owns the schema it creates, so deploy before the first local Postgres run | `lakebase.md` § 2, § 3, Recommended design | https://docs.databricks.com/aws/en/dev-tools/bundles/resources, https://docs.databricks.com/aws/en/oltp/projects/databricks-apps |
| No Unity Catalog secret resource exists for apps; an app reads a UC secret itself as its service principal (`GET /api/2.1/unity-catalog/secrets/{full_name}?include_value=true`), a job reads it with `dbutils.secrets.get(catalog=, schema=, key=)`; secrets live in `<catalog>.secrets`, written by a setup script, never by a bundle variable | `uc-secrets.md` Summary 4, 7; Recommended design | https://docs.databricks.com/api/workspace/secretsuc/getsecret, https://learn.microsoft.com/en-us/azure/databricks/security/secrets/unity-catalog-secrets |
| Serverless jobs run notebook, Python script, Python wheel, dbt and JAR tasks only; nothing runs Node; dependencies are pip-only through the task's `environments` spec, so scheduled agent logic is Python, or the job calls the app over HTTP within the 120 s cap | `scheduled-agents-and-email.md` Summary 1, § 1; `dabs-promotion.md` § Q1 schema facts | https://docs.databricks.com/aws/en/jobs/run-serverless-jobs, https://docs.databricks.com/aws/en/compute/serverless/dependencies |
| In-process timers are tolerated, not recommended: state is lost on restart and a horizontally scaled app runs the timer once per instance; Lakeflow Jobs are the documented place for batch work | `databricks-apps-node.md` Summary 9, § Q6 | https://docs.databricks.com/aws/en/dev-tools/databricks-apps/best-practices, https://docs.databricks.com/aws/en/dev-tools/databricks-apps/horizontal-scaling |
| Data promotion is `databricks fs cp -r <dir> dbfs:/Volumes/...` from the laptop, then a bundle-owned job running a local SQL file (`sql_task.file.path`) with `read_files(..., format => 'parquet')` or `COPY INTO` on the serverless warehouse | `dabs-promotion.md` Summary 8, § Q6 | https://docs.databricks.com/aws/en/query/formats/parquet, https://docs.databricks.com/aws/en/dev-tools/cli/reference/fs-commands |
| Claude on the workspace is `system.ai.claude-sonnet-5-5` through `/ai-gateway/anthropic` (Anthropic Messages shape) or `/ai-gateway/mlflow/v1` (OpenAI shape); the app's `DatabricksModel` must authenticate with the SDK's unified auth, not a static token | `scheduled-agents-and-email.md` § 2; `claude-dashboards-and-frontend.md` § Databricks as the provider; `databricks-apps-node.md` gap 4 | https://docs.databricks.com/aws/en/machine-learning/model-serving/query-anthropic-messages |
| Locally the documented path is `DATABRICKS_CONFIG_PROFILE=<PROFILE> npm run dev` against the workspace; a local DuckDB in place of the warehouse is this repo's own pattern, kept under `data/out/` (git-ignored) | `databricks-apps-node.md` § Q5; `uc-secrets.md` § 7 | `npx @databricks/appkit docs ./docs/configuration.md` |
| `databricks apps validate` runs `typegen`, `lint:ast-grep`, `typecheck`, `build` and `test` scripts when present; `eslint` is called by `npm run lint` today and is not installed (OA-009) | `databricks-apps-node.md` § Q1, gap 9 | `databricks apps validate --help` (CLI 1.20.0) |

## 4. The combined target tree

Markers: NEW (does not exist today), MOVED (from the path in brackets), UNCHANGED (path stays; content may change). Git-ignored paths are marked (ignored). Paths the bundle does not upload are marked (not synced).

```
aibi-demo-app/
├── CLAUDE.md                          UNCHANGED  working rules and routing table; rows added for docs/TECHNICAL-DESIGN.md, docs/stories/, jobs/, resources/
├── README.md                          UNCHANGED  set-up, the commands, the environment variables (today two lines; expanded)
├── package.json                       UNCHANGED  one `build`, one `start`; build-time packages in `dependencies`; `engines.node >=22.16`
├── package-lock.json                  UNCHANGED  committed; npm, not pnpm
├── .nvmrc                             NEW        22.16, the platform's Node
├── tsconfig.json                      UNCHANGED  client, shared, tests, scripts (noEmit)
├── tsconfig.server.json               NEW        server + shared + config, emitted to dist/ (AppKit template shape)
├── tsdown.server.config.ts            NEW        bundles server/server.ts to dist/server.js for `node` on 22.16 (or tsc emit; see § 5.5)
├── vitest.config.ts                   UNCHANGED  include glob already covers nested tests/**
├── eslint.config.js                   NEW        closes OA-009; the AppKit template's flat config
├── app.yaml                           NEW        shared default for the app: `command: [npm, run, start]`, env with valueFrom entries; no BANK_PROFILE (§ 5.4)
├── databricks.yml                     NEW        bundle root: include resources/*.yml, sync.exclude, variables, target `acc` (mode: production, host, root_path)
├── .env.example                       NEW        variable names only: BANK_PROFILE, DATABRICKS_CONFIG_PROFILE, MODEL_PROVIDER, STATE_BACKEND
├── .gitignore                         UNCHANGED  adds client/dist/, .claude/temp/, client/src/appKitTypes.d.ts (if generated per build)
├── .claudeignore                      UNCHANGED  adds client/dist/, jobs/.venv/
├── .pre-commit-config.yaml            UNCHANGED  mypy `files` widens to ^(data|jobs)/src/; ruff covers jobs/ and scripts/*.py
├── .python-version                    NEW        3.12 at the root so uv and ruff agree in data/ and jobs/ (data/.python-version exists today)
│
├── .github/                           NEW        (not synced)
│   ├── CODEOWNERS                     NEW        Victor on everything
│   └── workflows/
│       ├── ci.yml                     NEW        on PR and main: npm ci, lint, typecheck, vitest; uv sync + pytest in data/ and jobs/; pre-commit with SKIP=no-commit-to-branch
│       └── deploy.yml                 NEW        workflow_dispatch first, later push to main touching the bundle: OIDC, current-user me, bundle validate, deploy -t acc, bundle run cauchy, RUNNING poll
│
├── .claude/                                      (not synced; Cauchy-internal)
│   ├── project-config.json            UNCHANGED  Linear team CAU, branch and PR formats
│   ├── settings.json                  UNCHANGED  pins the cauchy plugin
│   ├── agents/
│   │   ├── README.md                  UNCHANGED  the panel table; gains the two story agents
│   │   ├── story-developer.md         NEW        one story per agent in a worktree; adapted from the sibling: npm test, vitest, uv run pytest, pre-commit, `databricks bundle validate -t acc --profile <PROFILE>`
│   │   ├── story-reviewer.md          NEW        read-only reviewer; checks the file plan, mirrored tests, SQL only in config/queries/, no BANK_PROFILE default in app.yaml, no secret value in YAML
│   │   ├── bank-ceo.md                UNCHANGED  the five experts, the CEO and the two critics stay as they are
│   │   ├── bank-expert-*.md           UNCHANGED
│   │   ├── frontend-design-critic.md  UNCHANGED
│   │   └── data-app-integrity-critic.md UNCHANGED
│   ├── reviews/                       MOVED (docs/reviews/)  the expert-panel reviews, ceo-decision.md, the two screen critiques and their round 2, README.md
│   ├── skills/draw-figures/           NEW        only once docs/figures/ has a generated figure; SKILL.md plus scripts/, copied from the sibling
│   ├── temp/                          NEW        (ignored) screenshots, figure caches, transcripts
│   └── worktrees/                     UNCHANGED  (ignored)
│
├── memory-bank/                                  (not synced)
│   ├── PROJECT-BRIEF.md               UNCHANGED  scope: Lakebase and the scheduled agents move from "out of scope" to "in scope since 2026-10-19", with the reason
│   ├── SYSTEM-PATTERNS.md             UNCHANGED  becomes the outline; the "as built" table and the chart rules move to docs/TECHNICAL-DESIGN.md
│   └── ACTIVE-CONTEXT.md              UNCHANGED  gains § Review trace; closes OA-009 and OA-014 as the steps land
│
├── docs/                                         (not synced)
│   ├── DESIGN.md                      MOVED (docs/demo-scenario.md)  the solution overview: the two banks, the scenario, the dataset; DESIGN.html beside it (moved from demo-scenario.html)
│   ├── TECHNICAL-DESIGN.md            NEW        source of truth: § Repository layout (this tree), § Contracts (profiles, query files, findings table), § Seams (DuckDB/warehouse, DuckDB/Lakebase, Anthropic/Databricks model), § Bundle, § Identities, § Change log; absorbs docs/migration.md and the SYSTEM-PATTERNS "as built" table; rendered .html beside it
│   ├── ROADMAP.md                     NEW        the migration steps of § 6 and the demo stories, one Linear story each
│   ├── RUNBOOK.md                     NEW        demo day (wake the warehouse and the Lakebase compute), the daily job, promoting a new dataset, rotating a secret, stopping the apps between demos
│   ├── DEMO-SCRIPT.md                 NEW        PROJECT-BRIEF deliverable 5: the under-ten-minutes walk of the app, per bank
│   ├── figures/                       NEW        diagram fragments the pages embed; generated, never hand-edited
│   ├── stories/
│   │   └── TEMPLATE.md                NEW        the sibling's template with `task: typescript | python | bundle | docs | mixed`, and "on serverless with AppKit" in the Goal line
│   └── research/                      UNCHANGED  the six notes of 2026-10-19 and this file (untracked today; committed in step 1)
│       ├── databricks-apps-node.md
│       ├── dabs-promotion.md
│       ├── uc-secrets.md
│       ├── lakebase.md
│       ├── scheduled-agents-and-email.md
│       ├── claude-dashboards-and-frontend.md
│       └── repo-layout.md
│
├── resources/                         NEW        one bundle resource per file, <name>.<type>.yml; source_code_path and file paths are `..`-relative
│   ├── cauchy.app.yml                     NEW        app book-desk-cauchy: source_code_path: .., config.env BANK_PROFILE=cauchy, warehouse, genie space, serving endpoint or model service, postgres, reports volume; user_api_scopes [genie]
│   ├── cauchy.genie_space.yml             NEW        the Cauchy Genie space, serialized definition in genie/cauchy.json
│   ├── cauchy.dashboard.yml               NEW        the embedded AI/BI dashboard (PROJECT-BRIEF deliverable 2), file dashboards/cauchy.lvdash.json
│   ├── state.postgres.yml             NEW        postgres_projects, postgres_roles, postgres_databases, postgres_catalogs for the findings and dashboards state
│   ├── landing.volume.yml             NEW        the Parquet landing volume per bank catalog
│   ├── load.job.yml                   NEW        sql_task per bank over data/sql/load_<bank>.sql on the serverless warehouse; schedule_pause_status variable
│   ├── agents-cauchy.job.yml              NEW        the daily agent job for Cauchy (see § 5.1 for what the task runs); timezone Europe/Amsterdam; on_failure email
│   └── gateway.model_services.yml     NEW        optional: book_desk_<bank>.gateway.analyst in front of system.ai.claude-sonnet-5-5 (open question 6)
│
├── dashboards/                        NEW        <bank>.lvdash.json pulled back with `bundle generate`, as the sibling does
├── genie/                             NEW        <bank>.json: the exported Genie space with instructions and the curated questions (the draft is server/genie/model-genie.ts's system prompt)
│
├── config/
│   └── queries/*.sql                  UNCHANGED  59 files, one per query key, `:param` with `-- @param`; unqualified table names (§ 5.7)
│
├── shared/
│   ├── profiles.ts                    UNCHANGED  the bank profiles; gains `catalog: "book_desk_cauchy"`
│   └── api-types.ts                   UNCHANGED
│
├── client/
│   ├── index.html                     UNCHANGED
│   ├── vite.config.ts                 UNCHANGED  outDir becomes `dist` (not dist/<bank>); the bank comes from BANK_PROFILE ?? VITE_BANK_PROFILE
│   ├── public/                        UNCHANGED  brand/, fonts/
│   ├── dist/                          NEW        (ignored) built by the platform, served by the server
│   └── src/                           UNCHANGED  App.tsx, main.tsx, nav.ts, index.css, components/, hooks/, lib/, pages/
│       └── appKitTypes.d.ts           NEW        generated by `npm run typegen` when the analytics plugin is adopted; never hand-edited (open question 8)
│
├── server/
│   ├── server.ts                      UNCHANGED  the entry; serves client/dist; reads DATABRICKS_APP_PORT; refuses to start in production without BANK_PROFILE
│   ├── config.ts                      UNCHANGED  adds STATE_BACKEND, DATABRICKS_APP_PORT, the catalog from the profile
│   ├── data/
│   │   ├── query-service.ts           UNCHANGED  the QueryService seam
│   │   ├── duckdb-query-service.ts    UNCHANGED  local
│   │   ├── databricks-query-service.ts NEW       warehouse implementation (statement execution or AppKit analytics; open question 4)
│   │   └── sql-files.ts               UNCHANGED
│   ├── state/                         NEW        the state seam of lakebase.md: StateStore over a two-method driver
│   │   ├── store.ts                   NEW        run/all over $1..$n parameters; applies migrations/ at startup
│   │   ├── duckdb-driver.ts           NEW        local
│   │   ├── postgres-driver.ts         NEW        @databricks/lakebase pool, deployed
│   │   ├── findings.ts                MOVED (server/agents/findings-store.ts)  the findings queries over the store
│   │   └── migrations/001_findings.sql NEW       plain SQL both engines accept; later 002_dashboards.sql
│   ├── agents/
│   │   ├── registry.ts                UNCHANGED  the seven agents' rules
│   │   ├── runner.ts, narrator.ts, report.ts, types.ts  UNCHANGED
│   │   ├── scheduler.ts               UNCHANGED  local only; off when AGENT_SCHEDULER=off, which resources/<bank>.app.yml sets once the job exists
│   │   └── cli.ts                     UNCHANGED  `npm run agents`; the laptop's way to run the rules
│   ├── genie/                         UNCHANGED  curated-genie.ts, genie-service.ts, model-genie.ts
│   ├── model/                         UNCHANGED  anthropic-model.ts, databricks-model.ts (rewired to SDK auth and /ai-gateway), guards.ts, index.ts, model-service.ts
│   ├── mail/                          NEW        later story: digest.ts renders the table-based e-mail from the same spec as report.ts
│   └── routes/                        UNCHANGED  agents.ts, analytics.ts, genie.ts, meta.ts
│
├── tests/                                        (not synced) mirrors client/, server/, shared/
│   ├── server/
│   │   ├── server.test.ts             MOVED (tests/server/api.test.ts)  createServer end to end over data/out when present
│   │   ├── agents/runner.test.ts      MOVED (tests/server/agents.test.ts)
│   │   ├── data/sql-files.test.ts     MOVED (tests/server/sql-files.test.ts)
│   │   ├── model/model.test.ts        MOVED (tests/server/model.test.ts)
│   │   └── state/store.test.ts        NEW        the two drivers run the same migrations and queries
│   ├── client/                        NEW        when the first component test is worth writing (jsdom and testing-library are installed)
│   └── shared/                        NEW        profiles.test.ts: every profile has a catalog, a dev port, a brand
│
├── scripts/                                      run by hand
│   ├── qualify-queries.mjs            UNCHANGED  qualifies config/queries/*.sql with <catalog>.<schema>; called by the platform build with the bank's catalog (§ 5.7)
│   ├── screenshots.mjs                UNCHANGED  the visual smoke run; takes --cauchy URLs for the deployed apps
│   ├── setup_workspace.py             NEW        once per workspace, idempotent, parts in order: catalogs book_desk_cauchy with schemas book, secrets, gateway; UC secrets from environment variables (graph_client_secret, anthropic_api_key); READ SECRET grants to the app principals; the deploy service principal's federation policy. Run with `uv run --project jobs`
│   └── upload_data.py                 NEW        `databricks fs cp -r data/out/<bank> dbfs:/Volumes/book_desk_<bank>/landing/parquet` with --profile, then `bundle run load -t acc`
│
├── data/                                         the generator; data/src, data/tests, data/out not synced
│   ├── README.md                      UNCHANGED
│   ├── pyproject.toml                 UNCHANGED  package bankgen
│   ├── .python-version                UNCHANGED
│   ├── uv.lock                        UNCHANGED
│   ├── src/bankgen/                   UNCHANGED  calendar, cli, context, fixtures, frame, generate, load, rng, validate, profiles/, tables/
│   ├── tests/                         UNCHANGED  already mirrors src/bankgen
│   ├── sql/                           NEW        (synced) load_cauchy.sql: CREATE OR REPLACE TABLE book_desk_<bank>.book.<table> AS SELECT * FROM read_files('/Volumes/...', format => 'parquet'), the three v_* views; referenced by resources/load.job.yml
│   └── out/                           UNCHANGED  (ignored) <bank>.duckdb, <bank>/*.parquet, fixtures/, app-state.duckdb, reports/, screenshots/
│
└── jobs/                              NEW        the Python that runs on serverless; its own project, never a root pyproject (§ 5.3)
    ├── pyproject.toml                 NEW        package bookdesk; exact runtime pins from serverless environment 6 plus anthropic, msal, databricks-sdk>=0.154.0; hatchling so a wheel can be built if python_wheel_task is chosen
    ├── uv.lock                        NEW
    ├── src/
    │   ├── bookdesk/                  NEW        logic, named by concern
    │   │   ├── queries.py             NEW        reads ../config/queries/*.sql, the same files the app reads; runs them on the warehouse via the SDK
    │   │   ├── agents/                NEW        registry.py (the rules, ported from server/agents/registry.ts), runner.py, guard.py (inventedNumbers verbatim), narrator.py
    │   │   ├── model/                 NEW        anthropic client over /ai-gateway/anthropic with the job's SDK token
    │   │   ├── state/                 NEW        psycopg session to Lakebase as the job identity; the same findings table
    │   │   ├── reports/               NEW        the HTML per finding and the digest to the reports volume
    │   │   └── mail/                  NEW        graph.py: msal client credentials, POST /users/<mailbox>/sendMail
    │   └── tasks/                     NEW        thin execution files, about ten lines each
    │       ├── run_agents.py          NEW        --bank, --as-of; one call into bookdesk.agents.runner
    │       └── send_digest.py         NEW        --bank; one call into bookdesk.mail
    └── tests/                         NEW        mirrors src/bookdesk; a parity test reads server/agents/registry.ts and asserts the same agent keys and query keys
```

What is deliberately absent: a root `pyproject.toml` (§ 5.3); a second copy of the SQL per bank (§ 5.7); `tests/smoke.spec.ts` (the visual smoke is `scripts/screenshots.mjs`, which already fails on console errors and overflow); `.claude/explainers/` (nothing to explain yet); `cohorts/` and `template/` (course-specific).

## 5. Conflicts and how the tree resolves them

### 5.1 Logic in Python modules and thin tasks, versus a TypeScript app

`course-assistant` keeps every rule in `src/course_assistant/` and runs it from `src/tasks/*.py` as `spark_python_task` on synced source files. Our rules live in `server/agents/registry.ts`, and a serverless job cannot run Node (`scheduled-agents-and-email.md` § 1). Three ways out, in the order the tree prefers:

| Option | What runs on the schedule | What the tree holds | Cost |
|---|---|---|---|
| (a) Python port | `jobs/src/tasks/run_agents.py` → `bookdesk.agents.runner`, the rules ported to `bookdesk/agents/registry.py` | the whole `jobs/` subtree; `tests/jobs/.../test_parity.py` keeps the two registries' keys equal | two implementations of seven rule sets; the SQL and the number guard are shared, the arithmetic is not |
| (b) Job calls the app | a ten-line `jobs/src/tasks/run_agents.py` that POSTs to `https://<app>.databricksapps.com/api/agents/run?bank=cauchy` and polls | `jobs/` shrinks to one task and the mail module; `server/routes/agents.ts` gains a trigger-and-poll pair | the app must be running at 06:30 and each run must return within 120 s per call; the job's identity needs CAN_USE on the app |
| (c) In-app scheduler | `server/agents/scheduler.ts` as today, `compute_max_instances: 1` | nothing new | tolerated, not recommended; lost on restart; no e-mail without Graph code in the app |

The tree is drawn for (a) because it is the only one the platform documents; (b) is a strict subset of the same tree. The convention "logic in modules, execution in thin files" applies per runtime: TypeScript logic in `server/`, executed by `server/server.ts` and `server/agents/cli.ts`; Python logic in `jobs/src/bookdesk/`, executed by `jobs/src/tasks/`. The sibling's "no wheel, synced sources" rule is kept as the default (`spark_python_task: python_file: ../jobs/src/tasks/run_agents.py`, `sys.path` only in the task file); `jobs/pyproject.toml` can still build a wheel for `python_wheel_task` if the `for_each_task` fan-out needs an importable package. Open question 1.

### 5.2 Tests mirror `src`, versus `tests/server` and `tests/client`

The sibling has one source root (`src/`), so `tests/` mirrors it directly. We have three TypeScript roots (`client/src`, `server/`, `shared/`) and two Python projects. Resolution: the mirror starts one level down. `tests/server/<path>` mirrors `server/<path>` (`tests/server/data/sql-files.test.ts` tests `server/data/sql-files.ts`), `tests/client/<path>` mirrors `client/src/<path>`, `tests/shared/` mirrors `shared/`. `vitest.config.ts`'s `tests/**/*.test.ts` already matches. Python keeps its mirror inside each project (`data/tests/` already does; `jobs/tests/` will). Four existing files move (step 4); nothing else changes.

### 5.3 Where the Python scheduled-agent package lives next to the TypeScript app

Not at the root: the Apps build looks at the root for `package.json` and for Python dependency files, and a root `pyproject.toml` or `requirements.txt` would make the platform install a Python project inside the app container (`dabs-promotion.md` § Q3, "Install Node.js dependencies ... then Python deps if present"). Not in `data/`: that is the generator, laptop-only, excluded from sync. So `jobs/` at the top level, a uv project of its own like `data/`, synced to the workspace because the job's `python_file` paths resolve inside the synced tree. The app therefore carries `jobs/` as dead weight (a few hundred KB of text), which is harmless; `data/src` and `data/tests` stay out through `sync.exclude`. The two Python projects share nothing but `config/queries/` (read relative to the repo root) and the pre-commit hooks.

### 5.4 Where `app.yaml` lives when two apps share one tree

`app.yaml` must sit at `source_code_path`, and the app point at the repo root, so there is exactly one. It holds what the app share: `command: ['npm', 'run', 'start']` and the `valueFrom` entries whose resource keys are the same in both app resources (`sql-warehouse`, `genie-space`, `serving-endpoint`, `postgres`, `reports`). The bank pin lives only in the bundle: `resources/cauchy.app.yml` `config.env: [{name: BANK_PROFILE, value: cauchy}]`, which overrides `app.yaml` per app. `app.yaml` carries no `BANK_PROFILE` default, so a UI deploy of the bare tree would start an unpinned server; `server/server.ts` refuses to start when `NODE_ENV=production` and `BANK_PROFILE` is unset, with a message naming the bundle. Deploys therefore go through the bundle only, which is the sibling's rule anyway. The skill's warning that `${var.*}` may not substitute inside `config.env` is respected: the pin is a literal, and resource ids reach the app through `valueFrom`, not through variables in `config.env`.

### 5.5 `devDependencies` versus the platform build

The platform runs `npm install` then `npm run build` in its container; the docs say build-time packages belong in `dependencies` and that `NODE_ENV=production` in the environment skips `devDependencies`. Today `vite`, `typescript`, `tailwindcss`, `@tailwindcss/vite`, `@vitejs/plugin-react`, `@fontsource/*` and `tsx` are all dev. Resolution, both halves: move those (and `tsdown` if adopted) to `dependencies`, and set `NODE_ENV=production` only inside the `start` script (`NODE_ENV=production node ./dist/server.js`, the template's form), never in `app.yaml` `env`. Test and lint tooling (`vitest`, `eslint`, `supertest`, `jsdom`, `@testing-library/*`, `playwright-core`, `concurrently`, `@types/*`) stays dev. The sibling's "exact runtime pins" is a Python rule; npm keeps its caret ranges with the committed lockfile, which is what `npm install` (no lockfile freeze for npm) will read. One `build` runs `typecheck`, the server bundle and one client build; `build:cauchy` go, since the platform builds once per app with `BANK_PROFILE` already in the environment.

### 5.6 One bundle root that must upload the app, versus `sync.paths` that uploads only `src/`

The sibling lists `sync.paths: [src, cohorts/<cohort>]`. We cannot: the app's `source_code_path` is the root and needs `package.json`, `client/`, `server/`, `shared/`, `config/`, `app.yaml`, `jobs/`, `data/sql/`. So `sync.exclude` instead: `data/src`, `data/tests`, `data/out`, `docs/`, `memory-bank/`, `tests/`, `.claude/`, `.github/`, `**/*.duckdb`; `.gitignore` already removes `node_modules/`, `dist/`, `client/dist/`, `.env`, `.venv/`.

### 5.7 One set of queries, two catalogs

Victor decided one catalog per app (`book_desk_cauchy`). `config/queries/*.sql` are unqualified and AppKit reads them verbatim. The tree keeps one set (the sibling's "SQL beside the module", here "SQL in `config/queries/`", and this repo's rule that the filename is the query key) and qualifies at build time: a `prebuild` script runs `node scripts/qualify-queries.mjs --catalog book_desk_${BANK_PROFILE} --schema book --out config/queries` inside the platform's build copy, so the repo stays unqualified and local DuckDB keeps working. The alternative, `config/queries/<bank>/`, doubles 59 files and is what the abandoned `-alt` worktree tried; not proposed. If the warehouse's default catalog can be set per app principal instead, the prebuild step is dropped. Open question 7.

### 5.8 `docs/` for the product, `.claude/` for Cauchy

The sibling keeps design audits in `.claude/reviews/` and strips `.claude/` before sharing the repo. Our `docs/reviews/` (expert-panel reviews, CEO decision, screen critiques) is internal reasoning of the same kind, not something a prospect's engineer reads. They move to `.claude/reviews/`; `docs/` keeps what a reader of the demo needs (`DESIGN.md`, `TECHNICAL-DESIGN.md`, `RUNBOOK.md`, `DEMO-SCRIPT.md`). `docs/research/` stays in `docs/` because `TECHNICAL-DESIGN.md` will cite it as evidence, the way the sibling's design cites its probes.

### 5.9 Two documents claiming the design

`memory-bank/SYSTEM-PATTERNS.md` today carries the full "as built" table, the chart rules and the decisions; the sibling's memory bank is an outline and `TECHNICAL-DESIGN.md` wins where they differ. Resolution: `TECHNICAL-DESIGN.md` is created from `docs/migration.md` (deleted) plus that table; `SYSTEM-PATTERNS.md` keeps Toolchain, Local setup, Shape (one paragraph and the diagram), Decisions (one line each, pointing at the design section) and Known risks, and gains the header sentence "the detail is in `docs/TECHNICAL-DESIGN.md`, which wins".

### 5.10 Layout set by `databricks apps init`, versus a hand-built app

`SYSTEM-PATTERNS.md` says "Layout is whatever `databricks apps init` produces; do not reshape it", and the app was never scaffolded. The target tree is the template's layout (`server/server.ts`, `client/`, `config/queries/`, `app.yaml`, `databricks.yml`, `tsconfig.server.json`, `tsdown.server.config.ts`, `dist/server.js`) extended with the sibling's conventions around it, so the sentence becomes true by construction without running `init` over the existing tree. Whether `server/server.ts` becomes `createApp()` is open question 4; the paths do not change either way.

### 5.11 Secrets

The sibling writes UC secrets once from a setup script into `<catalog>.secrets`; the platform offers apps only scope-backed secret resources. Resolution: `scripts/setup_workspace.py` creates `book_desk_<bank>.secrets` and writes `graph_client_secret` (and `anthropic_api_key` only if the Anthropic path is kept); the app reads with the REST call of `uc-secrets.md` § 2 as its service principal; the job reads with `dbutils`. No secret value in `app.yaml`, `databricks.yml`, `.env.example` or a bundle variable; the pre-commit baseline keeps `.env` out.

### 5.12 Confidence rule wording

The sibling's `CLAUDE.md` replaced the "95%" number with a five-item cited checklist. This repo's `CLAUDE.md` keeps the number. The tree does not force the change; the story template assumes the checklist (its sections answer the five items). Recommended but optional: adopt the checklist when `CLAUDE.md` is next edited (step 7).

## 6. Migration steps, in order

Each step is one commit on a Linear branch; the message type is given. Steps 1 to 6 change nothing visible in the demo. Every Databricks command takes `--profile <PROFILE>`; none deploys.

| # | Commit | What changes | npm scripts and config files |
|---|---|---|---|
| 1 | `docs: add the Databricks research notes and the target layout` | Track `docs/research/` (six notes plus this file) | none |
| 2 | `chore: pin Node 22, add eslint, drop recharts, take the patch bumps` | `.nvmrc`, `package.json` `engines`, `eslint.config.js` from the template, remove `recharts`, `npm update` for `@databricks/appkit-ui`, `@anthropic-ai/sdk`, `@tanstack/react-query`, `lucide-react`, `vitest`; close OA-009 | `lint` now runs; `package.json`, `package-lock.json`, `.nvmrc`, `eslint.config.js`, `memory-bank/ACTIVE-CONTEXT.md` |
| 3 | `refactor: one build and one start per app, as the platform runs them` | `client/vite.config.ts` outDir `dist`, bank from `BANK_PROFILE ?? VITE_BANK_PROFILE`; `server/server.ts` serves `client/dist`, port from `DATABRICKS_APP_PORT ?? PORT`, binds `0.0.0.0`, refuses production without `BANK_PROFILE`; server emitted to `dist/server.js`; build-time packages to `dependencies`; `NODE_ENV=production` only in `start`; run `npm run build && npm start` under Node 22.16 once | `build` = `npm run typecheck && npm run build:server && npm run build:client`; `build:server` = `tsc -b tsconfig.server.json && tsdown -c tsdown.server.config.ts`; `build:client` = `vite build --config client/vite.config.ts`; `start` = `NODE_ENV=production node ./dist/server.js`; `typecheck` = `tsc -p tsconfig.json --noEmit`; `start:cauchy` become `BANK_PROFILE=cauchy npm start`; `dev*` unchanged; files `package.json`, `tsconfig.server.json`, `tsdown.server.config.ts`, `client/vite.config.ts`, `server/server.ts`, `server/config.ts`, `.gitignore` (`client/dist/`) |
| 4 | `test: mirror server/ under tests/server` | `git mv` the four test files to `tests/server/server.test.ts`, `tests/server/agents/runner.test.ts`, `tests/server/data/sql-files.test.ts`, `tests/server/model/model.test.ts`; add `tests/shared/profiles.test.ts` | `vitest.config.ts` unchanged |
| 5 | `feat: declare the bundle with one app per bank` | `databricks.yml` (target `acc`, host from `dabs-promotion.md`, `root_path`, `sync.exclude`, variables `warehouse_id` lookup, `genie_space_cauchy`, `schedule_pause_status`), `app.yaml`, `resources/cauchy.app.yml`, `.env.example`; `databricks bundle validate -t acc --profile <PROFILE>` settles whether two apps may share a path | `databricks.yml`, `app.yaml`, `resources/*.app.yml`, `.env.example`, `.claudeignore` |
| 6 | `ci: test on every pull request, deploy the bundle by OIDC on request` | `.github/workflows/ci.yml` (npm ci, lint, typecheck, test; `uv sync --frozen` and `pytest` in `data/`; pre-commit with `SKIP=no-commit-to-branch`), `.github/workflows/deploy.yml` (`workflow_dispatch`, OIDC, `current-user me`, validate, deploy, `bundle run cauchy`, RUNNING poll; `databricks/setup-cli` pinned by SHA at 1.20.0), `.github/CODEOWNERS`; needs the service principal and federation policy of `dabs-promotion.md` gap 1 before it can run | `.github/**` |
| 7 | `docs: move the design into docs/, the memory bank back to an outline` | `git mv docs/demo-scenario.md docs/DESIGN.md` (and the `.html`); write `docs/TECHNICAL-DESIGN.md` from `docs/migration.md` and the SYSTEM-PATTERNS "as built" table, then delete `docs/migration.md`; `docs/ROADMAP.md` from § 6 and the demo stories; `docs/RUNBOOK.md`; `docs/stories/TEMPLATE.md`; `docs/DEMO-SCRIPT.md` skeleton; `CLAUDE.md` routing table and (optionally) the checklist wording; `SYSTEM-PATTERNS.md` trimmed; `PROJECT-BRIEF.md` scope lines; render the `.html` with `/cauchy:docs-md-to-html` | `CLAUDE.md`, `memory-bank/*`, `docs/*` |
| 8 | `chore: keep the reviews and the story agents under .claude/` | `git mv docs/reviews .claude/reviews`; add `.claude/agents/story-developer.md` and `story-reviewer.md` adapted from the sibling (vitest, `uv run pytest`, `pre-commit`, `bundle validate -t acc --profile <PROFILE>`, the file plan, mirrored tests); update `.claude/agents/README.md`, `SYSTEM-PATTERNS.md` and `TECHNICAL-DESIGN.md` references; `.gitignore` `.claude/temp/` | `.claude/**`, `.gitignore` |
| 9 | `feat: promote the Parquet into the two bank catalogs` | `data/sql/load_cauchy.sql` (CTAS from `read_files`, the three views), `resources/landing.volume.yml`, `resources/load.job.yml`, `scripts/upload_data.py`, `shared/profiles.ts` `catalog`; `scripts/qualify-queries.mjs` gains an in-place mode; `prebuild` qualifies when `BANK_PROFILE` is set; `.pre-commit-config.yaml` ruff covers `scripts/*.py` | `prebuild` = `node scripts/qualify-queries.mjs --from-profile`; files `data/sql/*`, `resources/landing.volume.yml`, `resources/load.job.yml`, `scripts/upload_data.py`, `shared/profiles.ts`, `package.json`, `.pre-commit-config.yaml` |
| 10 | `feat: one state store over DuckDB locally and Lakebase deployed` | `server/state/` (store, two drivers, `migrations/001_findings.sql`), `git mv server/agents/findings-store.ts server/state/findings.ts` and rewrite over the store; `@databricks/lakebase` in `dependencies`; `STATE_BACKEND` in `server/config.ts`; `resources/state.postgres.yml`; `postgres` resource and `LAKEBASE_ENDPOINT` in the two app resources; `tests/server/state/store.test.ts` | `package.json`, `server/state/**`, `server/config.ts`, `server/server.ts`, `resources/state.postgres.yml`, `resources/*.app.yml` |
| 11 | `feat: the model speaks to the workspace as the app's service principal` | `server/model/databricks-model.ts` on SDK unified auth and `/ai-gateway/anthropic` (or `/ai-gateway/mlflow/v1`), endpoint name from `DATABRICKS_SERVING_ENDPOINT_NAME`; `serving_endpoint` resource (or `resources/gateway.model_services.yml` with `uc_securable MODEL_SERVICE`) in both app resources; exercised locally with `MODEL_PROVIDER=databricks DATABRICKS_CONFIG_PROFILE=<PROFILE>`; closes OA-014 | `server/model/*`, `resources/*.app.yml`, optionally `resources/gateway.model_services.yml`, `memory-bank/ACTIVE-CONTEXT.md` |
| 12 | `feat: the daily agents as a serverless job per bank` (after open question 1) | `jobs/` project (option a: the port; option b: the trigger task), `resources/agents-cauchy.job.yml`, `AGENT_SCHEDULER=off` in the app resources' `config.env`, `jobs/tests/`; `ci.yml` adds `jobs/`; mypy `files: ^(data|jobs)/src/` | `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `jobs/**`, `resources/agents-*.job.yml`, `resources/*.app.yml` |
| 13 | `feat: the workspace setup script, the Genie spaces and the dashboards in the bundle` | `scripts/setup_workspace.py` (catalogs, schemas `book`, `secrets`, `gateway`; UC secrets; grants; federation policy), `genie/<bank>.json`, `dashboards/<bank>.lvdash.json`, `resources/<bank>.genie_space.yml`, `resources/<bank>.dashboard.yml`; `docs/RUNBOOK.md` gains the setup order | `scripts/setup_workspace.py`, `genie/**`, `dashboards/**`, `resources/*.genie_space.yml`, `resources/*.dashboard.yml`, `docs/RUNBOOK.md` |

After step 13 the only laptop-only artefacts are `data/out/` and `.env`, as `docs/migration.md` § "What stays local only" intended, minus the in-process scheduler.

## 7. Open questions for Victor

1. **Agents on the schedule: Python port (a), job calls the app (b), or in-app scheduler for the demo (c)?** The tree is drawn for (a); (b) removes `jobs/src/bookdesk/agents/` and the parity test; (c) removes `jobs/` entirely for now. Decides step 12 and how much of `jobs/` exists.

    Victor, 2026-10-19: (a); the agents are Python Databricks agents (MLflow `ResponsesAgent` interface, Agent Framework) and the jobs are Python; step 12 and `jobs/` stand, their shape is CAU-2165's.

2. **One bundle with two `apps` sharing `source_code_path: ..`, or two targets each deploying one app?** Step 5's `bundle validate -t acc --profile <PROFILE>` is the test; if the shared path is refused, `resources/cauchy.app.yml` stays per bank and `targets:` gains `acc-cauchy`.

    Open action: OA-025 (bundle shape).

3. **Move `docs/reviews/` to `.claude/reviews/`?** The sibling's rule says yes (internal reasoning); the reviews are also the evidence behind the agents' thresholds, which a prospect's engineer might find persuasive. If they stay, `docs/reviews/` is kept and `TECHNICAL-DESIGN.md` cites it.

    Victor, 2026-10-19: the project description names `docs/reviews/` as a source of truth, so the reviews stay there and `TECHNICAL-DESIGN.md` cites them.

4. **AppKit `createApp()` now, or hand-written Express with the same file paths?** Same tree either way; `createApp()` deletes `server/routes/analytics.ts` and `server/genie/*` in favour of the plugins and adds `appkit.plugins.json` and `client/src/appKitTypes.d.ts`; Express keeps the DuckDB seam cheap and needs `server/data/databricks-query-service.ts` written by hand.

    Victor, 2026-10-19: neither; the server becomes FastAPI serving the API and the built React client (CAU-2165), so `server/` is Python in the target tree.

5. **Rename `docs/demo-scenario.md` to `docs/DESIGN.md`?** Convention says yes; the name is referenced from `data/README.md`, `.claude/agents/README.md` and the reviews, all updated in step 7.

    Victor, 2026-10-19: `docs/DESIGN.md` is in the design document set the project description names (CAU-2157); whether `demo-scenario.md` becomes it is that story's call.

6. **A `gateway.model_services.yml` (`book_desk_<bank>.gateway.analyst`) as the sibling does, or `system.ai.claude-sonnet-5-5` bound directly as a `serving_endpoint`?** The first gives the demo its own budget and inference log and a line to show a prospect; the second is one resource fewer.

    Victor, 2026-10-19: neither now; Claude is called through the Anthropic API with the key as a Unity Catalog secret, and a gateway service or endpoint is a later switch.

7. **Query qualification: `prebuild` rewrite in the platform's build copy (proposed), a per-app default catalog on the warehouse principal, or `config/queries/<bank>/`?** The first keeps one set of files and the local DuckDB path; the second needs a check that AppKit's analytics plugin honours a default catalog; the third doubles the files.

    Open action: OA-029 (query qualification).

8. **Is `client/src/appKitTypes.d.ts` committed or generated per build?** `typegen` needs a warehouse; committing it lets a laptop without a profile type-check, generating it keeps the repo free of generated code. Only matters if question 4 is answered "AppKit".

    Victor, 2026-10-19: moot; after the Python port FastAPI's own OpenAPI replaces AppKit's typegen (`memory-bank/SYSTEM-PATTERNS.md` § Standards).

9. **Adopt the sibling's five-item confidence checklist in `CLAUDE.md`, and the review loop (story-developer, story-reviewer) for this repo's stories from step 7 on?** The template in `docs/stories/TEMPLATE.md` assumes both.

    Victor, 2026-10-19: yes; done by CAU-2152 (the checklist in `CLAUDE.md`, the agents under `.claude/agents/`, the template under `docs/stories/`).

10. **Profile name for `acc`, the GitHub environment name, the deploy service principal's name (`sp-deploy-aibi-demo`?) and the mailbox for the digest** are carried over from `dabs-promotion.md` and `scheduled-agents-and-email.md` and gate steps 6, 12 and 13; none is picked here.

    Victor, 2026-10-19: the profile is `aibi-acc` and the mailbox `bookdesk@cauchy.io`; the GitHub environment and the service principal's name are OA-022.
