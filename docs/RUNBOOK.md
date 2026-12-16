# Book Desk Runbook

How the Book Desk is operated: the deploy, the email, the AI/BI dashboard and Genie space, the agents' traces, what runs every day, the app restarts, the
secret rotation, the data rebuild and the local setup.

| | |
|---|---|
| **Status** | Current for `main` at e828ea6 on 2026-10-19 (CAU-2157 added the header, the summary and the sections after § Email; § Deploy is CAU-2159's, § Email CAU-2154's). What is not built yet is named on the line that needs it, with its story |
| **Date** | 2026-10-19 |
| **Author** | Victor Kuznetsov, with Claude Code |
| **Rests on** | `docs/TECHNICAL-DESIGN.md` § Identities and permissions, § The bundle and the promotion pipeline, § Email, § Data; `docs/stories/CAU-2159.md`, `CAU-2154.md`, `CAU-2160.md`, `CAU-2172.md` |
| **Workspace** | acc, `cauchy-dev1`: `https://adb-971256932836835.15.azuredatabricks.net`, CLI profile `aibi-acc`, always passed explicitly |

## Summary

Nothing of the Book Desk runs on a schedule on acc yet: the apps start with `AGENT_SCHEDULER=off`,
no job of this repository is deployed, and the OKR email (CAU-2155, by hand only) and the hourly dashboard
refresh (CAU-2164) are in progress or planned. The two apps, `book-desk-cauchy`,
were deployed by hand on 2026-10-19 with the Lakebase project for their state, and are stopped
by default (§ Deploy › The first deploy); `deploy.yml` deploys them from `main` once CAU-2179 has
declared its identity in `CauchyIO/databricks`. The mail jobs are in the bundle and run by hand
as the managed sender once deployed and granted (§ Email, CAU-2211). Every command below takes `--profile aibi-acc` on the workspace and
prints no secret; a dry run comes first wherever the script offers one.

## Deploy

The repository is a Databricks Asset Bundle (`databricks.yml`, `resources/`): two apps,
`book-desk-cauchy`, their Lakebase state and the warehouse binding, promoted to
the acc workspace `adb-971256932836835.15` (CLI profile `aibi-acc`, always passed explicitly).
Nothing deploys without Victor's go. Since CAU-2179 every deploy comes from `main` by GitHub
Actions, under a service principal that signs in by OIDC and holds no secret (§ GitHub Actions:
the identity and the policy); the deploys by hand below are the record of how acc was built.

### What a deploy does

1. `uv run scripts/build_apps.py` (after `npm ci` in `src/`) builds each app folder in place:
   `npm run build` writes the bank's client into `src/apps/<bank>/dist/`, the engine `src/bookdesk`
   becomes a wheel with the shared queries inside (`wheels/`), and `requirements.txt` names that
   wheel and pins every runtime dependency at its `uv.lock` version. Each app's source is its own
   folder (`resources/apps.yml`: `src/apps/cauchy`), as CLI 1.20.0 expects; the folder
   holds no `package.json` or `pyproject.toml`, so the platform runs no Node step: it runs
   `pip install -r requirements.txt` and `python -m bookdesk` there (CAU-2158).
2. Only the two folders reach the workspace, without their client sources (`databricks.yml`
   `sync`): the declaration (`app.yaml`, `profile.json`, `okr.yaml`, `agents.py`, `ask.py`,
   `queries/`) and the built `dist/`, `wheels/` and `requirements.txt`.
3. `databricks bundle validate -t acc --profile aibi-acc`: the warehouse lookup by name, both
   apps, the Lakebase resources. One warning is expected, the deployer's own folder ("workspace
   folder has permissions not configured in bundle"; a run against `main` at e828ea6, CAU-2157). The
   `CAN_CONNECT_AND_CREATE` warnings `docs/stories/CAU-2159.md` recorded are gone since PR #14
   set the project's permission to `CAN_USE`.
4. `databricks bundle deploy -t acc --profile aibi-acc` uploads the two folders and creates or updates
   the resources. The first deploy creates the Lakebase project `book-desk` (0.5 to 2 CU,
   scale to zero), its role, the two databases and the two Unity Catalog catalogs
   `book_desk_<bank>_state`, and the app with their service principals.
5. `databricks bundle run book_desk_cauchy -t acc --profile aibi-acc`: a
   deploy uploads and updates but does not restart the app; `run` starts it on the new code. A
   stopped app takes its new source only here: `bundle plan` lists a new `source_code_path` as
   "skip, no active deployment" while the app is stopped (CAU-2158, the move from `.stage/`).
6. `databricks apps get book-desk-cauchy --profile aibi-acc --output json | jq .app_status` until
   `RUNNING`; the URL is `.url`.

### The first deploy, by hand (Victor)

The app are stopped by default (`lifecycle.started: false`): a standard Databricks app bills while
it runs and does not scale to zero. `bundle deploy` updates them without starting them;
`bundle run` starts each on the new code; stop them when done:

```sh
databricks apps stop book-desk-cauchy --profile aibi-acc
```

`deploy.yml` does the same: it deploys, starts both, waits for RUNNING, and stops them again.

The deploy also creates the Lakebase project `book-desk` (Postgres 17, 0.5 to 2 CU) with one
database per bank and its catalogs. Its compute scales to zero: it suspends after five idle
minutes (`suspend_timeout_duration`) and resumes on the next connection, so an idle demo pays
for storage only. The apps keep their findings in DuckDB until CAU-2161 moves them there.

Before: `scripts/setup_acc.py` has run (the catalogs, schemas, volume and secret exist, CAU-2172),
the data is published (CAU-2160), and the CI service principal below is optional for this step.

```sh
(cd src && npm ci)
uv run scripts/build_apps.py
databricks bundle validate -t acc --profile aibi-acc
databricks bundle deploy -t acc --profile aibi-acc
databricks bundle run book_desk_cauchy -t acc --profile aibi-acc
```

Then the apps' service principals exist and need their reads (the user's queries run on their own
behalf; the principal reads for the agents):

```sh
uv run scripts/setup_acc_apps.py --profile aibi-acc            # dry run: lists the eight grants and the two thumbnails
uv run scripts/setup_acc_apps.py --profile aibi-acc --apply
uv run scripts/setup_acc_apps.py --profile aibi-acc --apply    # "nothing to do" for the grants; the thumbnails upload again
```

The thumbnails on the Apps page are `resources/thumbnails/<bank>.png`, built from each bank's official file under `src/apps/<bank>/ui/public/brand/`: after a logo or a skin's `--bank-band` changes, refresh them with `node scripts/thumbnails.mjs` (after `npm ci` in `src/`), commit the PNGs, then `--apply` as above (CAU-2216).

`USE CATALOG` on `book_desk_<bank>`, `USE SCHEMA` and `SELECT` on `<bank>`, `USE SCHEMA` on
`secrets`, `READ SECRET` on `anthropic_api_key` (the last two unused since CAU-2386, retired in a
follow-up).

The model needs no secret and no grant of ours (CAU-2386). The app run with
`MODEL_PROVIDER=databricks` (`resources/apps.yml`): Databricks-hosted Claude through Unity Gateway,
the Anthropic SDK at `https://adb-971256932836835.15.azuredatabricks.net/ai-gateway/anthropic` with
the model service `system.ai.claude-sonnet-5-5`, as the app's own service principal, its OAuth token
taken afresh from the Databricks SDK on every call. A caller needs `USE CATALOG` on `system`, `USE
SCHEMA` on `system.ai` and `EXECUTE` on the service; on acc `account users`, which holds every
service principal, has the three (`databricks grants get-effective schema system.ai --profile
aibi-acc`). Check `/api/health` on the started app: `"model": {"provider": "databricks", "model":
"system.ai.claude-sonnet-5-5"}`. The app's log line `book desk api up (... model: ...)` does not reach
the log on acc (the package sets up no handler for its INFO lines), so the health endpoint and one
question are the check (OA-068). A `PERMISSION_DENIED` from the gateway in the log means the
principal lacks one of the three; the grant, on Victor's go, is the skill's (`databricks grants
update model_service system.ai.claude-sonnet-5-5 --json '{"changes":[{"principal":"<application
id>","add":["EXECUTE"]}]}' --profile aibi-acc`, with `USE_SCHEMA` and `USE_CATALOG` on the parents).
The apps' Unity Gateway calls and their cost are in the gateway's usage tables, not in a key's
console.

Checks, in the criteria's words:

- The URL opens and shows the bank's landing page with live figures: `/api/health`
  says `"source": "databricks"` and `"profile": "cauchy"`.
- On-behalf-of: `/api/health` and `/api/whoami` as a signed-in user say `"onBehalfOf": true` and
  `on behalf of <email>`; one question on the Ask page, then the warehouse's query history
  (`databricks query-history list --profile aibi-acc` or the SQL UI) shows the user, not the
  app's principal. The users must have `SELECT` on the data themselves (CAU-2172 granted
  victor@cauchy.io); a prospect account needs the same grants.
- A model call from the app: the Ask page answers a free question with the model named
  (`system.ai.claude-sonnet-5-5`).

State on 2026-10-19: Victor deployed by hand from PR #14's branch, merged as 0ba4835: the apps
at 21:22 UTC and the Lakebase project at 21:27 (`databricks apps list`, `databricks postgres
list-projects`, `--profile aibi-acc`: `book-desk-cauchy` and `projects/book-desk`,
created by victor@cauchy.io; the app carry the `postgres` resource and scope), and both are
stopped, as the paragraph at the top of this section says. The eight grants of
`scripts/setup_acc_apps.py` are in place (`databricks grants get`
on `catalog book_desk_<bank>`, `schema book_desk_<bank>.<bank>`, `schema book_desk_<bank>.secrets`
and `secret book_desk_<bank>.secrets.anthropic_api_key` list each app principal). The log of the
21:30 start holds no warning `Unity Catalog secret ... could not be read`; the `READ SECRET`
answer (OA-059) is `model.provider` in `/api/health` on the next start.

### GitHub Actions: the identity and the policy

Every deploy comes from `.github/workflows/deploy.yml`, on a push to `main` that touches the bundle or
by hand (`gh workflow run deploy.yml`), as the service principal `sp-deploy-aibi-demo-app-acc`. The
principal, its GitHub federation policy (subject
`repo:CauchyIO@230841692/aibi-demo-app@1418019430:environment:acc`) and its membership of
`grp-aibi-demo-app-acc`, an ADMIN of the workspace, are code in `CauchyIO/databricks`
(`deployment-identities/terraform.tfvars`, entry `aibi-demo-app-acc`), applied by that repository's
`account.yml` (CAU-2217, PR #17, run 40414796778 on 2026-10-26). Nothing is created in a console or
with an account CLI here, and the repository holds no secret.

- **Sign-in.** `DATABRICKS_AUTH_TYPE=github-oidc` with the repository variables (not secrets)
  `DATABRICKS_HOST` and `DATABRICKS_CLIENT_ID`, the principal's application id from the root's
  `identities` output. They are repository variables, not `acc` environment ones, because
  `ci.yml` reads `DATABRICKS_CLIENT_ID` in a job-level `if`, where environment variables are not
  visible. `ci.yml` validates the bundle under the same principal on a push to `main` only: the `acc`
  environment admits `main` alone, so a pull request, whose workflow its author controls, never
  gets the token of a workspace-admin principal.
- **One state.** The acc target's `root_path` is the principal's home,
  `/Workspace/Users/${var.deploy_application_id}/.bundle/aibi-demo-app/acc`, with
  `deploy_application_id` looked up by the principal's display name. The direct engine's state,
  `state/resources.json`, lives there, so no deploy creates a second copy of a resource.
- **One deployer.** The target's `run_as` is the principal, and `bundle validate` refuses a
  `run_as` that differs from the deploying identity ("apps do not support a setting a run_as user
  that is different from the owner"). So a laptop deploy fails at validate, and the workflow is
  the only deploy. The jobs without their own `run_as` (the app stop of CAU-2254, the dashboard
  refresh) run as the principal.
- **The log.** `current-user me` names the principal; `bundle plan` lists what the deploy will
  create, change or delete before it does.
- **A destructive plan stops.** A deploy that would delete or recreate a resource (a dashboard, a
  schema) fails with "the deployment requires destructive actions": a push never approves one. Read
  the failed run's plan step, then `gh workflow run deploy.yml --repo CauchyIO/aibi-demo-app --ref
  main -f approve_destructive=true` (or tick the box in the Actions tab), which adds `--auto-approve`
  to that run only.

#### The move from the laptop, once (2026-10-27, CAU-2179)

Until then every deploy came from Victor's laptop, and the state lived under
`/Workspace/Users/victor@cauchy.io/.bundle/aibi-demo-app/acc/state`. The move, in this order, so that
no run deploys into an empty state:

1. Merge this change while `DATABRICKS_CLIENT_ID` is still unset: its `deploy.yml` run fails at
   sign-in and changes nothing.
2. Copy the three state files (`resources.json`, `deployment.json`, `metadata.json`) from Victor's
   `state/` folder into the principal's, with `databricks workspace export` and `import` as Victor,
   a workspace admin.
3. Check with `databricks bundle plan -t acc`. Validate refuses Victor as deployer, so run it with the
   acc target's `run_as` set to the user in a scratch copy only, never committed. Expected: the
   two AI/BI dashboards recreated (their `parent_path` moves with `root_path`, so their ids and URLs
   change; the apps do not use them), the experiments renamed, the Genie spaces and the jobs
   updated, and nothing else created.
4. Set the two repository variables:

   ```sh
   gh variable set DATABRICKS_HOST --repo CauchyIO/aibi-demo-app --body https://adb-971256932836835.15.azuredatabricks.net
   gh variable set DATABRICKS_CLIENT_ID --repo CauchyIO/aibi-demo-app --body <the principal's application id>
   ```

5. Give `grp-aibi-demo-app-acc` ownership of the Unity Catalog objects the bundle manages: the
   principal is a workspace admin, which grants nothing in Unity Catalog, and they were owned by
   Victor, so the first CD run (40421205947) failed its plan on `USE CATALOG`. `uv run
   scripts/setup_acc.py --profile aibi-acc --part owners`, then the same with `--apply`, as the
   owner: the two data catalogs, the two `_state` catalogs and the two `traces` schemas.
6. Run `deploy.yml` by hand. Its plan step must show the step 3 plan, plus a `permissions` update on
   every resource the principal now manages (run 40423618024); since the plan recreates the two
   dashboards, run it with `approve_destructive=true` after reading it. The deploy, the two starts
   and the two stops must succeed.
7. Give the managed mail sender `CAN_READ` on the new files folder, where the mail jobs' code now is
   (`scripts/setup_acc.py` finds the folder through the principal's name): `uv run
   scripts/setup_acc.py --profile aibi-acc --part grants --grant f6f69c79-3235-4360-a7dc-1401c1e1b4be
   --job-principal`, then the same with `--apply`.
8. Leave the old folder under Victor's home in place until a second CD run has passed; then delete it.

### Rollback

A deploy is a snapshot of `main`. To roll back, re-run `deploy.yml` on the previous commit
(`gh workflow run deploy.yml --ref <sha>`; the environment and the policy do not care which
commit). A deploy by hand is refused at validate since CAU-2179 (§ GitHub Actions above). The Lakebase state is not touched by an app deploy; a schema change in the store is
CAU-2161's to version. `databricks apps logs book-desk-cauchy --profile aibi-acc` tails the app.

### The laptop

After `uv run scripts/build_apps.py`, `cd src/apps/<bank> && databricks apps run-local --profile
aibi-acc --prepare-environment --app-port 8030 --port 8031` installs the folder's
`requirements.txt` into its own environment and runs its `app.yaml` through the platform's local
proxy, as the platform would; the proxy forwards the profile's identity headers, and
`/api/whoami` on the proxy port names the developer. Pass `--env BANK_DATA_DIR=<repo>/data/out`
for DuckDB (the folder has no `data/out`).
Data is DuckDB unless `DATABRICKS_WAREHOUSE_ID` is set, in which case the warehouse driver runs
as the profile's user. Dev is the laptop and nothing else: the bundle has one target, `acc`, so
there is no development-mode copy to deploy into the workspace by mistake.

## Email

Mail leaves Databricks as `noreply@cauchy.io` through Microsoft Graph with a token from the Unity
Catalog service credential `mailsender`. The mechanism, the token sources and the fallback are in the
docstring of `src/bookdesk/adapters/graph_mail.py`, the one Graph call site of the package. In a job
the token comes through `dbutils.credentials` first. If that route fails, the adapter asks the SDK's
`generate_temporary_service_credential`, the route Arie's East US send verified (CAU-2211). There is
no app registration secret, no client secret and no Graph entry under any `book_desk_<bank>.secrets`:
nothing to copy, rotate or expire. Any workflow with a subject, an HTML body and recipients calls
`deliver` in-process (the OKR mail, CAU-2155; the dashboard refresh, CAU-2164) or adds the thin task
`src/jobs/send_mail.py` to its job.

### What is in place, and who owns it

| Piece | State on 2026-10-20 | Owner |
|---|---|---|
| The mail access connector in the foundation's shared tier | azure-foundation PR #323 (CAU-2148) | foundation operator |
| The `mailsender` service credential on the East US metastore, bound to acc (`adb-971256932836835.15`, CLI profile `aibi-acc`) | `CauchyIO/databricks` PR #9, merged and applied | metastore admin (foundation) |
| The sender mailbox `noreply@cauchy.io`, scoped to the identity in Exchange Online | In place | foundation operator |
| The managed sender `aibi-demo-mail-sender-acc`, application ID `f6f69c79-3235-4360-a7dc-1401c1e1b4be`: workspace `USER`, `ACCESS` on `mailsender`, the run-as role for arie@cauchy.io and victor@cauchy.io | `CauchyIO/databricks` PR #11 (`mail_service_credentials.eastus.managed_senders.aibi_demo_acc`), per PR #2's `docs/mail-eastus.md`. Never recreated, and never granted `ACCESS` by hand | Arie (governance) |
| The East US proof | Arie, 2026-10-20: job 657176023609596, run 647251736548782, Graph 202, delivered to Arie and Victor. The ungranted `foundation-mail-denied-acc` was refused with `PERMISSION_DENIED` (run 272077693878272). Source: PR #2's `docs/mail-eastus.md` | done |
| The jobs `mail_smoke`, `okr_report_cauchy` in the bundle, run as the sender | `databricks.yml` `include`; `mail_run_as_application_id` set once, in `targets.acc.variables` (CAU-2211) | the deployer |
| The sender's grants in this repository | `scripts/setup_acc.py --job-principal`, after the deploy (below) | the deployer |
| The CI principal's run-as role on the sender | Missing. Needed before `deploy.yml` deploys these jobs from `main` (CAU-2179, OA-180) | Arie (governance) |

Read-only check: `databricks service-principals list --profile aibi-acc` lists
`aibi-demo-mail-sender-acc` with the application ID above. `databricks credentials get-credential
mailsender --profile aibi-acc` answers "no privileges" to a human, because `ACCESS` is limited to the
declared senders.

### The jobs' grants, after a deploy

`ACCESS` on `mailsender` gives no data. What the jobs read is granted by `scripts/setup_acc.py`, per
bank: `USE CATALOG`; `USE SCHEMA` and `SELECT` on the bank schema; `USE SCHEMA` on `secrets`; `READ
SECRET` on `anthropic_api_key` (unused since CAU-2386: the jobs call the model through Unity Gateway
as the sender, whose `EXECUTE` on `system.ai.claude-sonnet-5-5` comes with `account users`). It also grants `CAN_USE` on `_XXS_SQL_WAREHOUSE` and `CAN_READ` on the
bundle's synced files folder (the deployer's `<root_path>/files`), where the tasks, the engine and the
mail body are. It grants no volume and nothing else. Each grant is looked up before it is added, and
added by a PATCH that never removes another principal's grant. Run it after `bundle deploy`, which
creates the files folder; before that, an apply reports the folder as skipped.

```sh
uv run scripts/setup_acc.py --profile aibi-acc --part grants --grant f6f69c79-3235-4360-a7dc-1401c1e1b4be --job-principal           # dry run: ten lines
uv run scripts/setup_acc.py --profile aibi-acc --part grants --grant f6f69c79-3235-4360-a7dc-1401c1e1b4be --job-principal --apply   # then "nothing to do"
```

When a different principal deploys (the CI principal of CAU-2179), its `root_path` differs. Run the
grant again as that principal, or pass `--bundle-files`.

### The smoke job

`resources/mail_smoke.job.yml` is a paused job, run by hand only. It runs serverless (environment 6)
as the sender. It sends `src/jobs/mail_smoke.html`, a synthetic body synced with the bundle, to the
job parameter `to` (victor@cauchy.io by default):

```sh
databricks bundle run mail_smoke -t acc --profile aibi-acc
databricks bundle run mail_smoke -t acc --profile aibi-acc --params to=<approved address>
```

`bundle run` prints the run URL. The task's output names the route and Graph's answer, for example
`send_mail: 1 recipient(s): sent through ServiceCredentialTokenSource (dbutils), Graph answered 202`,
or `(sdk, after dbutils <error type>)` when the first route failed. A refused credential raises
`CredentialError` with both routes' error types and codes, and never a message or a token. Record the
job id, the run id and the run URL on the Linear issue. The denial is already proven (the table above).

### The OKR report

`resources/okr_report.job.yml` defines `okr_report_cauchy`. They run by hand only
(OA-071: no schedule), serverless (environment 6, with the package's runtime pins), as the sender, with
a failure mail to Victor. The task `src/jobs/okr_report.py` evaluates every domain of
`src/apps/<bank>/okr.yaml` on the warehouse. It asks the shared narrator for a paragraph per domain
(Databricks-hosted Claude through Unity Gateway as the sender, `system.ai.claude-sonnet-5-5`, CAU-2386;
the task's first line says `model from Unity Gateway ... as the job's run-as identity`), and sends one
mail, the full report attached, to the job parameter `to` (victor@cauchy.io by default):

```sh
databricks bundle run okr_report_cauchy -t acc --profile aibi-acc
```

The last line of the task's output gives the subject, the domains, the sizes, the model calls and the
delivery line. Every task has `max_retries: 0`, `retry_on_timeout: false` and
`disable_auto_optimization: true`, so a run sends at most once. Before repairing or re-running a failed
run, check whether the mail arrived: Graph may have accepted it.

Where to see a run: the URL `bundle run` prints; Jobs & Pipelines in the workspace (`book-desk mail
smoke`, `book-desk okr report cauchy`); `databricks jobs list-runs --job-id
<id> --profile aibi-acc` for the history; `databricks jobs get-run-output <task run id> --profile
aibi-acc` for the task's output.

### From a laptop

`uv run python src/jobs/send_mail.py --subject "Book Desk: mail smoke" --to victor@cauchy.io
--body-path src/jobs/mail_smoke.html` and `MODEL_PROVIDER=none uv run python src/jobs/okr_report.py
--bank cauchy --to victor@cauchy.io --token-source none` write the rendered mail under `data/out/mail/`
(`<stamp>-<subject>.html`, the envelope as `.json`, the attachments beside them) on DuckDB, and send
nothing. The acc job is the reference; the laptop shows what would go out. A developer whose own
identity is granted on the connector can send with `MAIL_TOKEN_SOURCE=azure` after `az login`
(`DefaultAzureCredential`, the same `.default` scope). `MAIL_TOKEN_SOURCE=none` forces the write, even
in a job. `okr_report.py --warehouse-id <id> --profile aibi-acc` reads acc's data from the laptop.

### Limits

Inline attachments under 3 MB each, and the whole request under 4 MB. A larger mail is refused before
any call, and before the laptop writes anything; it would need a draft message and an upload session,
which are not implemented. Exchange Online allows 30 messages per minute and 10,000 recipients per day
per mailbox. On-demand sends from the app are out of scope: the app's principal has no access to
`mailsender`. If ever needed, the app triggers the smoke job's task with `CAN_MANAGE_RUN` (PR #2's
`docs/mail-validation-reference/README.md`).

## AI/BI dashboard and Genie space

Beside each app, one AI/BI dashboard and one Genie space over the bank's catalog (CAU-2183,
`docs/TECHNICAL-DESIGN.md` § AI/BI dashboards and Genie spaces). They are bundle resources
(`resources/aibi.yml`), so the same `bundle deploy` as the apps creates and updates them; nothing is
created by hand. They cost nothing at rest: each query runs on `_XXS_SQL_WAREHOUSE` when a viewer
opens a page or asks a question.

| Surface | Bundle key | Name in the workspace |
|---|---|---|
| Cauchy Bank dashboard | `dashboards.dashboard_cauchy` | Cauchy Bank · Book Desk: savings outflow and the interest-only cohort |
| Cauchy Bank Genie space | `genie_spaces.genie_cauchy` | Cauchy Bank · Ask the book |

All four sit in the bundle's `resources` folder under the deployer's home
(`/Workspace/Users/<deployer>/.bundle/aibi-demo-app/acc/resources`), with `CAN_MANAGE` for
`CauchyAdmin`, `admins` and the deployer. A viewer needs `SELECT` on `book_desk_<bank>.<bank>` and
`CAN_USE` on the warehouse, as an app user does: the dashboard runs every query as its viewer and a
Genie space answers as its user. Numbers take the viewer's locale for their separators.

### Change one

1. Edit `src/apps/<bank>/aibi/dashboard.yaml` (pages, datasets by saved-query key, widgets) or
   `genie.yaml` (the bank's own instruction lines); the Genie sample questions are the bank's
   `ask.py`, so a new curated question reaches the space on the next build.
2. `uv run scripts/build_aibi.py` rewrites `dashboard.lvdash.json` and `genie.geniespace.json`;
   commit them with the declaration (`tests/apps/test_aibi.py` fails on a stale file).
3. `uv run scripts/aibi_figures.py --duckdb` (laptop) or `--profile aibi-acc` (warehouse) prints
   every widget computed as the dashboard does and as the app's page does; it exits 1 on a
   difference. Run it again after a data republish (CAU-2180 moves the September figures).
4. Merge; the deploy updates both surfaces. Do not edit a deployed dashboard in the UI: the next
   deploy refuses while the workspace copy differs from the file, and `bundle deploy --force` would
   overwrite the edit. Copy a UI change back into the declaration instead.

### The first deploy and its check (AC3 of CAU-2183, the session's)

1. `uv run scripts/build_apps.py`, `databricks bundle validate -t acc --profile aibi-acc`, then
   `databricks bundle plan -t acc --profile aibi-acc`: on `main` after the merge it lists
   `create` for the two dashboards, the two spaces and their four permission entries, and nothing
   else that this story added (the app folders' own changes are those stories').
2. `databricks bundle deploy -t acc --profile aibi-acc`. The direct engine publishes each dashboard after creating or updating it (`publishDashboard` in the CLI's `bundle/direct/dresources/dashboard.go`).
3. `databricks bundle summary -t acc --profile aibi-acc` prints each surface's URL.
4. `uv run scripts/aibi_genie_check.py --profile aibi-acc` prints each dashboard's published URL and
   asks each space its six sample questions, one conversation each: every answer must carry SQL and
   read only `book_desk_<bank>.<bank>` (a table outside it is listed and the exit code is 1).
5. In Chrome, open each published dashboard and each page (Savings outflow and Interest-only cohort;
   Acquired-book delinquency and CD repricing): every widget renders, no "unsupported widget
   definition" and no query error; take one screenshot per page and attach them to CAU-2183 with
   the script's output.
6. The dashboard's "Ask Genie" button is not wired yet: `uiSettings.genieSpace` needs the space id
   this first deploy creates (OA-092).

### In the demo

Open the app first, then the bank's dashboard from **Dashboards** in the workspace sidebar (or the
URL from step 3) to show the same figures in Databricks' own surface, then the bank's space from
**Genie** and ask one of its sample questions; the SQL Genie wrote is under **Show code**. Rehearse
the questions before the room fills: a Genie answer is generated, not scripted.

## Traces

Each app writes its agents' MLflow traces to its own bank's catalog: the spans are rows of Delta
tables in `book_desk_<bank>.traces`, and the bank's experiment is the entry point in the UI (CAU-2186,
CAU-2190; `docs/TECHNICAL-DESIGN.md` § The agents). Everything is a bundle resource
(`resources/experiments.yml`) created by the same `bundle deploy` as the apps, in this order: the
schema `traces`, the experiment bound to it (a trace location is set when an experiment is created and
never changes; the experiment creates the tables), then the app, whose resources give its principal
`CAN_EDIT` on the experiment and `MODIFY` on the four tables (`resources/apps.yml`). The app gets the
experiment's id (`MLFLOW_EXPERIMENT_ID`), `MLFLOW_TRACKING_URI=databricks` and the warehouse MLflow
reads with (`MLFLOW_TRACING_SQL_WAREHOUSE_ID`). No setup script and no hand step. On the laptop the
traces go to the file store under `data/out/mlruns`; tests write none.

| App | Experiment (bundle key) | Tables and views |
|---|---|---|
| `book-desk-cauchy` | `/Workspace/Users/<deployer>/.bundle/aibi-demo-app/acc/book-desk-cauchy-traces` (`experiments.agents_cauchy`) | `book_desk_cauchy.traces.agents_otel_spans`, `_otel_logs`, `_otel_metrics`, `_otel_annotations`; views `agents_trace_unified`, `agents_trace_metadata` |

Who reads them: `CauchyAdmin` and `admins`, as for the apps: `CAN_MANAGE` on the experiment (the
target's) and `USE SCHEMA` and `SELECT` on `traces` (the schema's grants). A member also needs `USE
CATALOG` on the bank's catalog, which comes with the data grants every user of the app needs
(`scripts/setup_acc.py --grant`), and `CAN USE` on a warehouse to open the Traces tab. The bank's app
principal writes; nobody else does. The traces sit in a schema of their own rather than the data
schema: the Ask model reads every table of the data schema, and every reader of the data would read
every trace. The experiments sit under the deployer's root path rather than `/Workspace/Shared`,
whose `users` `CAN_MANAGE` every object would inherit.

When CAU-2179's principal takes over the deploy, the root path moves and the bundle creates new
experiments there; they can be bound to the same location (several experiments may share one), so
the traces stay in the tables. The schemas then have to be bound to the new deployment like the apps
(OA-125). CAU-2186's experiments `book-desk-<bank>-agents` had no location and cannot get one: the
deploy that brings these resources replaces them (a recreate of `experiments.agents_<bank>`), and
their traces stay in the deleted experiments, restorable for 30 days.

Every trace carries the tags `bank` and `agent` and the signed-in user's address as
`mlflow.trace.user` (none for a job):

| `agent` | What ran | Spans |
|---|---|---|
| the agent's key (`deposit_outflow_watch`, `rate_gap_watch`, …) | A findings agent, from Findings or `POST /api/agents/<key>/run` | `agent_run`, with a `narrate` span per new finding the model rewrites |
| `ask` | A question in Ask | `ask` |
| `senior_analyst` | A dashboard build (CAU-2162) | `dashboard_build`, `domain_analyst:<domain>`, the tool calls and each Anthropic call |
| `okr_narrator` | A domain paragraph of the OKR mail | `narrate_okr_domain` (the jobs trace nothing until they have an experiment) |

### In the demo

In the workspace sidebar, **Experiments**, then `book-desk-<bank>-traces` and its **Traces** tab
(pick `_XXS_SQL_WAREHOUSE` when asked: the traces are read from the tables); filter by the `agent`
tag or by the user. Open a trace to show the steps: an Ask trace holds the question and the answer
with its SQL; a dashboard build every tool call (the saved query or the SQL and its rows) and each
model call with its prompt and reply; an agent run its bank, month and findings, with the narrator's
rewrite of each new one. Then show that the same traces are a table, in the SQL editor on
`_XXS_SQL_WAREHOUSE` (`tags` is a map, `trace_metadata` a variant):

```sql
SELECT request_time, tags['bank'] AS bank, tags['agent'] AS agent,
       trace_metadata:['mlflow.trace.user']::string AS user, state, execution_duration_ms
FROM book_desk_cauchy.traces.agents_trace_unified
ORDER BY request_time DESC
LIMIT 20;
```

No token or key is in a trace: the tags are names, and the forwarded token never reaches a span.

### After the deploy (AC2 of CAU-2190, the session's)

1. `uv run scripts/build_apps.py`, `databricks bundle validate -t acc --profile aibi-acc`, then
   `databricks bundle plan -t acc --profile aibi-acc`. Beside what is not deployed yet, the plan
   lists `create schemas.traces_cauchy` and its `grants`; for each experiment
   `create` (or `recreate`, when CAU-2186's `book-desk-<bank>-agents` were deployed) with its
   `permissions`; `update` for the app (the four table resources and the env); and the Lakebase
   project's permissions re-applied with the same ids, as since CAU-2186.
2. `databricks bundle deploy -t acc --profile aibi-acc`, then `databricks bundle run book_desk_cauchy`
   (`-t acc --profile aibi-acc`): the new env takes effect when the app starts.
3. `databricks tables list book_desk_cauchy traces --profile aibi-acc` lists the
   four `agents_otel_*` tables and the two views; `databricks grants get table
   book_desk_cauchy.traces.agents_otel_spans --profile aibi-acc` lists the app principal with `MODIFY`
   and `SELECT`; `databricks grants get schema book_desk_cauchy.traces --profile aibi-acc` the two groups
   and the principal's `USE_SCHEMA`.
4. `databricks apps logs book-desk-cauchy --profile aibi-acc` shows `MLflow
   tracing to experiment <id> at databricks, spans in Unity Catalog
   book_desk_<bank>.traces.agents_otel_spans`; `MLflow tracing disabled` means the experiment is
   missing or the principal cannot open it.
5. In each app, run one agent from Findings and ask one question in Ask.
6. Per bank, the demo query above on `_XXS_SQL_WAREHOUSE` (`databricks experimental aitools tools
   query "<sql>" --profile aibi-acc`), and `SELECT count(*) FROM book_desk_<bank>.traces.agents_otel_spans`.
   Every row names its own bank only; quote both results on CAU-2190.
7. `databricks bundle plan -t acc --profile aibi-acc` once more: `experiments.agents_<bank>` and
   `schemas.traces_<bank>` with their grants are unchanged. A `recreate` of an experiment here would
   mean its trace location reads back differently from the bundle's, and every deploy would replace it.
8. Stop the app (`databricks apps stop book-desk-cauchy --profile aibi-acc`).

## Every day

What runs on a schedule, and where to look. On 2026-10-19 nothing of this repository is
scheduled on acc (`databricks jobs list --profile aibi-acc` holds no Book Desk job).

| What | When | Where | State |
|---|---|---|---|
| The agents | On demand: the Findings page's run button (`POST /api/agents/run`) or `uv run python -m bookdesk.agents.cli --profile <bank> --as-of <month>`; on the laptop also the in-process scheduler, every 24 hours (`AGENT_INTERVAL_MIN`) | The app or the laptop | Built; on acc `AGENT_SCHEDULER=off`, and one job per agent on its cron is planned |
| The OKR email | By hand only (OA-071: no schedule), one job per bank | A serverless job through `mailsender`, run as the managed sender | Built (CAU-2155), in the bundle (CAU-2211, § Email › The OKR report) |
| The dashboard refresh | Hourly, picking up the schedules that are due; paused since 2026-10-22 to avoid cost (CAU-2238): set `pause_status: UNPAUSED` in `resources/dashboard_refresh.job.yml` and deploy to resume | A serverless job, run as the managed sender | Built (CAU-2164), in the bundle, paused |
| The app stop | Every hour outside working hours, Europe/Amsterdam: Mon–Fri 00:00–06:00 and 19:00–23:00 (`book-desk apps stop nights`), every hour of Saturday and Sunday (`book-desk apps stop weekends`); never between 07:00 and 18:59 Mon–Fri. Each run stops every app in the workspace whose compute is ACTIVE, whoever made it, and deletes none; an app still STARTING is left to the next run, since the platform refuses that stop (OA-245); a failed stop fails the run and mails victor@cauchy.io with the app and the error (`src/jobs/stop_apps.py`) | Two serverless jobs, `resources/apps_stop.job.yml`, run as the deployer (no `run_as`; stopping another user's app needs a workspace admin, so never the managed sender; the CAU-2179 principal needs the same right) | Built (CAU-2254), in the bundle, unpaused from the next deploy |

On acc the findings live in the app's DuckDB file and start empty after every deploy or restart
until CAU-2161 moves them to the provisioned Lakebase database: before a demo, start the app
(`bundle run`, § Deploy › The first deploy), open Findings and run the agents for the
story months (January, June and September 2026, the
months `memory-bank/ACTIVE-CONTEXT.md` OA-015 rebuilt the local state for). Start them a few minutes
before the room fills: the serverless warehouse takes seconds to wake (`memory-bank/SYSTEM-PATTERNS.md`
§ Known risks), and an OKR page over the XXS warehouse takes minutes until OA-048 is done.

## App restarts

A restart empties the app's findings. Restart when an app is `CRASHED`; the model needs no restart
after a grant change, since every call takes its token afresh (CAU-2386). Starting and stopping around a
demo is § Deploy › The first deploy: the app are stopped by default, and an app left running after 19:00 or
at a weekend is stopped within the hour by the app stop (§ Every day); to keep one up outside working hours,
set `pause_status: PAUSED` on both jobs in `resources/apps_stop.job.yml` and deploy. The Lakebase compute needs
nothing: it suspends after five idle minutes and resumes on the next connection.

```sh
databricks apps get book-desk-cauchy --profile aibi-acc --output json | jq '{app: .app_status, compute: .compute_status}'
databricks bundle run book_desk_cauchy -t acc --profile aibi-acc       # restarts on the deployed code
databricks apps logs book-desk-cauchy --profile aibi-acc --tail-lines 80
```

Run `bundle run` as whoever deployed last, since the bundle's state lives under the deployer's
home (`root_path` in `databricks.yml`); `databricks apps stop` and `databricks apps start` with the app's name
work for anyone with `CAN_MANAGE` on the app. Check `/api/health` afterwards: `source`
`databricks`, `profile` the bank, `model.provider` `databricks` and `model.model`
`system.ai.claude-sonnet-5-5`.

## Secret rotation

Nothing to rotate since CAU-2386: the apps and the jobs call the model through Unity Gateway with
their own Databricks identity, whose OAuth tokens the platform issues and the SDK refreshes. The
Anthropic key in `book_desk_<bank>.secrets.anthropic_api_key` is no longer read by the apps or the
jobs; deleting it and `setup_acc.py`'s secrets part is a follow-up. Until then, the procedure that
wrote it (`docs/research/uc-secrets.md` § 6 on rotation and audit): the value comes from
`ANTHROPIC_API_KEY` in the environment or the repo's `.env`, is sent in the one update call and is
never printed.

```sh
uv run scripts/setup_acc.py --profile aibi-acc --part secrets                # dry run: "rotate secret ..." per catalog
uv run scripts/setup_acc.py --profile aibi-acc --part secrets --rotate --apply
uv run scripts/setup_acc.py --profile aibi-acc --part probe                  # metadata only: updated, by whom
```

No app reads it any more, so no restart follows; revoke the old key at Anthropic. The mail has no
secret to rotate (§ Email). On the laptop, change `.env` only, or use the gateway (§ Local setup).

## Data rebuild

The data is synthetic and rebuilt from code; nothing on acc is edited by hand.

```sh
(cd src/bankgen && uv run bankgen all)                                                    # both banks: generate, load, validate, fixtures
uv run scripts/publish_data.py --profile aibi-acc --bank cauchy --warehouse _XXS_SQL_WAREHOUSE          # dry run
uv run scripts/publish_data.py --profile aibi-acc --bank cauchy --warehouse _XXS_SQL_WAREHOUSE --apply  # upload, CTAS, views, counts
```

A second `--apply` prints "nothing to do"; `--force` replaces every table and view; a count that
differs from the DuckDB file makes the exit code 1. The dialect check (`config/queries/README.md`
§ The dialect check) runs every query on both engines after a publish. The apps need no restart:
they read the tables at request time. A bundle job for the publish is OA-036; a change to the
generator that changes a figure needs the matching `bank-expert-*` review (`CLAUDE.md`).

## Local setup

Dev is the laptop (`docs/TECHNICAL-DESIGN.md` § Decisions, Dev is the laptop).

1. Node.js 24 (`src/.nvmrc`), `uv`, Python 3.11 for the engine (`.python-version`; the generator
   brings its own 3.12), Google Chrome for the screenshots, and the Databricks CLI only for work on
   acc (`databricks auth login --host https://adb-971256932836835.15.azuredatabricks.net --profile
   aibi-acc`; every command passes `--profile`).
2. `uvx pre-commit install --install-hooks`, then `uv sync` at the root and `npm ci` in `src/`
   (the client tooling lives with the client sources).
3. `cd src/bankgen && uv run bankgen all` writes `data/out/` (gitignored): Parquet per table and
   one DuckDB file per bank.
4. Optional, the model: `MODEL_PROVIDER=databricks DATABRICKS_CONFIG_PROFILE=aibi-acc` in the
   environment or `.env` (gitignored) calls `system.ai.claude-sonnet-5-5` through Unity Gateway as you
   (CAU-2386), the way the apps do on acc; or `ANTHROPIC_API_KEY=...` for the Anthropic API with a
   key. Without either the app runs with no model, the agents keep the rules text and Ask answers the
   curated questions.
5. `npm run dev` in `src/`: the API on 8000 (every bank under `src/apps/`), Cauchy Bank's client
   on 5176 (`npm run dev:cauchy`). `npm run screenshots` with the servers up
   checks every page in Chrome.
6. Checks before a commit: in `src/` `npm run lint`, `npm run typecheck`, `npm run build`,
   `MODEL_PROVIDER=none npm test`; at the root `MODEL_PROVIDER=none uv run pytest` and
   `uvx pre-commit run --all-files`; in `src/bankgen/` `uv run pytest -m unit`.
7. The state tests on Postgres as well, as CI runs them (CI pins the same tag by digest): `docker run -d --rm
   --name bookdesk-pg -e POSTGRES_HOST_AUTH_METHOD=trust -p 55432:5432 postgres:17.11-trixie`, then
   `BOOKDESK_TEST_POSTGRES="host=localhost port=55432 user=postgres dbname=postgres"
   BOOKDESK_TEST_POSTGRES_ROLES=1 MODEL_PROVIDER=none uv run pytest tests/bookdesk/state` (no skip), and
   `docker stop bookdesk-pg` removes the container.
8. The platform's way, on the laptop: `databricks apps run-local` (§ Deploy › The laptop).

Render: ``uv run <plugin>/skills/docs-md-to-html/scripts/md_to_html.py --brand <plugin>/brand --md docs/RUNBOOK.md --out docs/RUNBOOK.html --eyebrow "Runbook · CauchyIO/aibi-demo-app" --footer "CauchyIO/aibi-demo-app · branch \`main\`" --footer "2026-10-20"``.

### First Cauchy Bank deployment on acc

Cauchy Bank uses the shared Book Desk app in `src/apps/cauchy`. Before its first bundle deployment,
run the existing catalog setup with the `catalogs` part to create `book_desk_cauchy`, its `cauchy`
schema and the managed `raw` volume. Publish the book with
`uv run --python 3.12 scripts/publish_data.py --profile <PROFILE> --bank cauchy --warehouse _XXS_SQL_WAREHOUSE --apply`.
The publisher generates the synthetic book if needed and checks remote row counts against local DuckDB.
Apply the existing data-access setup for the intended readers and job identity. Once the app exists,
the app-grants setup can grant its service principal access to the data. Cauchy uses Unity Gateway.

The bundle creates the agent experiment and points its trace storage at `book_desk_cauchy.traces`.
The business tables and views live in `book_desk_cauchy.cauchy`. The app stores user state in
the Lakebase database `book_desk_cauchy`.
