# Cauchy Bank code components

The Cauchy folder supplies the identity, screens, queries and business rules for one bank. The shared React and Python packages turn those declarations into a running Book Desk app.

```mermaid
flowchart TD
    subgraph Browser["Browser · React"]
        UI["src/apps/cauchy/ui<br/>main.tsx, bank.tsx, pages, panels, skin.css"]
        Shell["src/ui<br/>shared app shell, pages and query hooks"]
        UI -->|"renderBankApp(BANK)"| Shell
    end
    subgraph Server["Databricks App · Python"]
        API["src/bookdesk/app.py and routes/<br/>FastAPI serves the UI and /api"]
        Bank["src/apps/cauchy<br/>profile.json, agents.py, ask.py,<br/>dashboards.py, genie_one.py, okr.yaml"]
        Loader["src/bookdesk/banks.py<br/>loads bank declarations"]
        Features["src/bookdesk/{agents,genie,okr,dashboards}<br/>findings, Ask, objectives and dashboards"]
        Queries["src/bookdesk/data<br/>saved SQL and query execution"]
        SQL["config/queries and src/apps/cauchy/queries<br/>shared and bank-specific SQL"]
        State["src/bookdesk/state<br/>findings, dashboard versions and schedules"]
        Model["src/bookdesk/model<br/>model client"]
        Bank --> Loader --> Features
        API --> Features
        API -->|"analytics routes"| Queries
        Features --> Queries
        SQL --> Queries
        Features --> State
        Features --> Model
    end
    Shell -->|"HTTP /api requests"| API
    Queries --> WH["SQL warehouse<br/>book_desk_cauchy.cauchy"]
    State --> PG["Lakebase Postgres"]
    Model --> GW["Databricks Unity Gateway"]
```

**Example — opening the mortgages page.** The [Cauchy route](../../src/apps/cauchy/ui/bank.tsx) selects the [mortgages page](../../src/apps/cauchy/ui/pages/mortgages.tsx). The page calls the [shared query hook](../../src/ui/hooks/use-analytics-query.ts) with `interest_only_affordability`. The [analytics route](../../src/bookdesk/routes/analytics.py) passes that key and its parameters to the query service, which runs the [saved SQL](../../src/apps/cauchy/queries/interest_only_affordability.sql) on the warehouse. React renders the returned rows.

| Outside the interactive request | Code and responsibility |
|---|---|
| Data preparation | [bankgen](../../src/bankgen) generates the synthetic book. The [publisher](../../scripts/publish_data.py) loads it into Unity Catalog and checks row counts. Local development reads DuckDB. |
| Build and startup | [build_apps.py](../../scripts/build_apps.py) builds the React client into `dist/` and packages the shared backend as a wheel. The [app manifest](../../src/apps/cauchy/app.yaml) launches `bookdesk` with Cauchy selected. |
| Native analytics and tracing | [aibi/](../../src/apps/cauchy/aibi) defines the native AI/BI dashboard and Genie space. [tracing.py](../../src/bookdesk/tracing.py) configures MLflow. The [experiment resource](../../resources/experiments.yml) selects the UC trace location. |
| Scheduled work | [src/jobs](../../src/jobs) contains the dashboard refresh and OKR report entry points. They run as Databricks jobs and reuse the backend code. |
