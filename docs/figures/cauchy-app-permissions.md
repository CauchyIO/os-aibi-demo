# Cauchy Bank app permissions on acc

This diagram describes the checked-out deployment configuration, setup scripts and runtime code for `book-desk-cauchy`. The data publication verified the banking tables and views. Effective app, user and job grants still require workspace verification.

```mermaid
flowchart LR
    ci["GitHub Actions · acc environment"] -->|OIDC| deploy["sp-deploy-aibi-demo-app-acc"]
    deploy -->|deploys bundle| app["book-desk-cauchy"]
    admins["CauchyAdmin and admins"] -->|CAN_MANAGE| app
    user["Workspace user"] -->|requires CAN_USE or higher| app
    app -->|forwarded user token| obo["Signed-in user's identity"]
    app -->|app OAuth credentials| sp["App service principal"]
    obo -->|CAN_USE| wh["Serverless SQL warehouse"]
    obo -->|SELECT via warehouse| data["book_desk_cauchy.cauchy"]
    obo -->|ai-gateway scope| one["Genie One comparison"]
    sp -->|CAN_USE| wh
    sp -->|SELECT via setup grants| data
    sp -->|CAN_RUN| genie["Cauchy Genie space"]
    sp -->|CAN_EDIT| exp["Cauchy MLflow experiment"]
    sp -->|MODIFY| traces["book_desk_cauchy.traces · four trace tables"]
    sp -->|EXECUTE| model["Unity Gateway · Claude Sonnet"]
    sp -->|CAN_CONNECT_AND_CREATE| pg["Lakebase · book_desk_cauchy"]
    job["Managed mail and refresh job identity"] -->|CAN_USE| wh
    job -->|SELECT| data
    job -->|EXECUTE| model
    job -->|table-specific SQL grants| pg
    job -->|ACCESS| mail["mailsender service credential"]
```

| Identity or path | Permission details and source |
|---|---|
| Deployment and app access | GitHub Actions authenticates as the deployment principal. The acc target grants `CAN_MANAGE` to `CauchyAdmin` and `admins`. A wider audience needs an app ACL granting `CAN_USE` or higher. [Bundle target](../../databricks.yml) · [Workflow](../../.github/workflows/deploy.yml) |
| Signed-in user | The app requests OAuth scopes `sql`, `genie`, `postgres` and `ai-gateway`. For interactive banking queries, the user's own grants govern access: `CAN_USE` on the warehouse, `USE CATALOG` on `book_desk_cauchy`, and `USE SCHEMA` and `SELECT` on `cauchy`. The AI/BI dashboard also runs as its viewer. The native Genie space has its own access check. The app binds that space separately from its Genie One comparison. [App declaration](../../resources/apps.yml) · [Dashboard and Genie](../../resources/aibi.yml) |
| App principal | The bundle binds the warehouse, Genie space, experiment, trace tables and Lakebase database. The setup script separately grants the app principal `USE CATALOG`, `USE SCHEMA` and `SELECT` for banking data. Gateway model calls require `USE CATALOG` on `system`, `USE SCHEMA` on `system.ai`, and `EXECUTE` on `system.ai.claude-sonnet-5-5`. The deployment uses Databricks OAuth. [Bindings](../../resources/apps.yml) · [Setup grants](../../scripts/setup_acc_apps.py) · [Model client](../../src/bookdesk/model/gateway.py) |
| Trace writer and readers | The app has `USE SCHEMA` on `traces` and a `MODIFY` binding on each of `agents_otel_annotations`, `agents_otel_logs`, `agents_otel_metrics` and `agents_otel_spans`. The experiment points to that UC schema. The schema grants `CauchyAdmin` `USE_SCHEMA` and `SELECT`. Readers also need parent catalog and warehouse access. [Experiment and grants](../../resources/experiments.yml) |
| Lakebase and dashboard sharing | The bundle grants the app and job identities project `CAN_USE`. The app connects as its service principal and owns its state schema. The backend checks dashboard ownership and sharing when serving end users. [Lakebase](../../resources/lakebase.yml) · [Dashboard routes](../../src/bookdesk/routes/dashboards.py) |
| Refresh and mail jobs | The managed sender reads the synced job files with `CAN_READ` and queries the banking schema with its own warehouse and UC read grants. In Lakebase it gets schema `USAGE`, `SELECT` on dashboards, versions and migrations, `SELECT/UPDATE` on schedules, and `SELECT/INSERT/UPDATE/DELETE` on runs. Mail delivery uses its separate `ACCESS` grant on the service credential. [Job grants](../../src/bookdesk/state/job_access.py) · [Workspace setup](../../scripts/setup_acc.py) · [Mail runbook](../RUNBOOK.md#email) |
