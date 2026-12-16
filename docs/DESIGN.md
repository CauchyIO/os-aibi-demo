# Book Desk

A branded Databricks App for Cauchy Bank, a fictional Dutch retail bank, on synthetic data: a prospect reads what the agents found this month, asks the book a question, follows the bank's objectives and key results, and, once the planned stories land, builds and schedules a dashboard and receives the OKR summary by email.

| | |
|---|---|
| **Status** | Solution overview, version 1 (CAU-2157). Describes `main` at e828ea6 and marks what is planned with the story that builds it; `docs/TECHNICAL-DESIGN.md` is the source of truth and holds every detail this page points to |
| **Date** | 2026-10-19 |
| **Author** | Victor Kuznetsov, with Claude Code |
| **Rests on** | The Linear project P-CAU-76 and Victor's decisions of 2026-10-19 in it; `memory-bank/PROJECT-BRIEF.md`; `docs/demo-scenario.md` (the bank and its stories); `src/apps/cauchy/okr.yaml` (the OKRs); `docs/research/` (the platform) |

## Summary

Prospects see Databricks as a data platform and AI/BI as another BI tool. The Book Desk makes the analytics story concrete: an app in the bank's own brand, over a synthetic book that carries the questions the bank's board already asks. Cauchy Bank asks who becomes a primary-bank customer and what that earns, after launching payment accounts in May 2025 and seeing its margin halve (`docs/demo-scenario.md` § What the bank is wrestling with).

Seven analytical agents compute what changed in the book with rules over saved SQL and let Claude rewrite only the wording, under a guard that rejects any figure the rules did not produce. A model-backed Ask page answers a plain question with the SQL that ran. The OKR pages judge 49 key results across ten domains against rules written in configuration. On the laptop everything runs over DuckDB; on the acc workspace the same Python app reads Delta tables through a serverless SQL warehouse as the signed-in user.

Built on `main`: the Python backend with the agents, the OKR module and the mail adapter, the React client, the data published to `book_desk_cauchy`, and a bundle with one target, `acc`, holding the app and the Lakebase project for their state, provisioned on 2026-10-19 and scaled to zero when idle. Planned: the app state written to Lakebase and personal dashboards (CAU-2156 and its four sub-issues, CAU-2161 in progress), the daily OKR email (CAU-2155, in progress), the deploy identity that lets `main` deploy itself (CAU-2179), and the first send of the OKR email from acc (CAU-2211: the mail jobs in the bundle, run as the managed mail sender; `mailsender` applied by `CauchyIO/databricks` PR #9).

## The bank and its stories

<!-- eyebrow: Story -->

One generator, one schema, two profiles: each bank sees its own currency, identifiers, payment rails, products and geography, and its own story events, each proven by a validation query (`docs/demo-scenario.md` § The dataset). Everything is synthetic; no client data appears anywhere.

| Bank | The board's question | What the data carries | Domains (desk pages and OKRs) |
|---|---|---|---|
| Cauchy Bank | Who becomes primary, and what does it earn? | The savings-rate cut that lags the market and the outflow behind it, payment-account adoption since May 2025, the interest-only mortgage cohort, a phishing wave on new payment accounts, the energy-label campaign | Deposits and margin, Loans and credit, Primary bank, Mortgages, Fraud, Customers |

The book itself is a fixed snapshot: two years of invented customers, accounts, loans and payments, from October 2024 to September 2026, observed as they stand on 30 September 2026. It is not live data, and it does not move with today's date: opening the app next month shows the same September 2026. That is on purpose: the stories happen in fixed months, the OKR targets are set against fixed starting points, and the tests check fixed figures, so the whole book is rebuilt at once when it changes, never topped up (technical design § Data).

The OKRs per domain were written from each bank's public strategy and the synthetic book, reviewed by five expert personas and a chief-executive persona (`docs/okr/`, `docs/reviews/okr/`). Every key result carries its formula, window, unit, direction, status rule with thresholds, query and caveats in `src/apps/<bank>/okr.yaml`; the app computes every position and status from that text and nothing else (technical design § Contracts › OKR configuration).

## User journeys

<!-- eyebrow: Journeys -->

| Journey | What the user does | State on `main` | Technical design |
|---|---|---|---|
| Read the findings | Opens Findings: one thread per agent and subject with the evidence, a priced proposal, who wrote the text, and Acknowledge or Dismiss | Built. On acc the findings are kept in Lakebase through the state seam (CAU-2161) | § The agents |
| Ask the book | Types a question; the model writes one read-only SELECT, the guard checks it, the warehouse runs it as the user, the answer shows the SQL and the identity | Built; without a model the curated questions answer and say so | § Natural language |
| Follow the OKRs | Opens Objectives and key results: per domain the key results with position, status and the rule that judged it | Built | § OKRs |
| Read a domain page | Deposits, loans, primary bank, mortgages, fraud, customers: charts and tables over the saved queries in the bank's brand | Built | § The client |
| Build and schedule a dashboard | Asks for a dashboard in plain words, keeps it, schedules its interpretation, shares it within the bank | Built: the storage and sharing (CAU-2161), the senior agent (CAU-2162) and the My dashboards pages (CAU-2163); in progress: the agent team in the app (CAU-2184); planned: the refresh job (CAU-2164) | § Dashboards |
| Receive the email | Gets the bank's OKR summary every morning, and each scheduled dashboard's interpretation, from `noreply@cauchy.io` | The OKR email is built (CAU-2155) and in the bundle, run by hand as the managed mail sender (CAU-2211); its first send from acc follows the deploy and the sender's grants; the dashboard mail is planned (CAU-2164) | § Email |

<!-- figure: system-overview | caption: Dev is the laptop and acc the only Databricks target: one FastAPI app per bank serves the React client and the API, reads the bank's Delta tables through the serverless warehouse as the signed-in user, and keeps its state in the Lakebase project through one state seam (CAU-2161), in DuckDB on the laptop. Dashed nodes are planned. -->

## Environments

<!-- eyebrow: Environments -->

Two environments, decided by Victor on 2026-10-19: dev is the developer's laptop, acc the only Databricks target, and every change reaches Databricks through code and pipelines.

| | Dev, the laptop | Acc, the workspace `cauchy-dev1` |
|---|---|---|
| Where | `npm run dev`: one FastAPI API on 8000 and the bank's Vite client (5176) | `adb-971256932836835.15.azuredatabricks.net`, Azure East US, CLI profile `aibi-acc` |
| Data | One DuckDB file per bank under `data/out/` | Delta tables in `book_desk_<bank>.<bank>` on the serverless warehouse `_XXS_SQL_WAREHOUSE` |
| App state | `data/out/app-state.duckdb` | The Lakebase project `book-desk`, one database per bank, bound to each app as its `postgres` resource (CAU-2161) |
| Model | Databricks-hosted Claude through Unity Gateway, `system.ai.claude-sonnet-5-5`, as the developer's CLI profile (or the Anthropic API with a key in `.env`) | Databricks-hosted Claude through Unity Gateway, `system.ai.claude-sonnet-5-5`, as the app's or job's own Databricks identity; no key (CAU-2386) |
| Who | The developer | Victor and whoever is given `CAN_USE`; the apps run as their own service principals, the user's queries on their behalf |
| How code arrives | The working tree | The bundle, by `deploy.yml` from `main` once its deploy identity exists (CAU-2179); until then Victor deploys by hand |

Cauchy's Databricks estate is being reorganised. Deploy identities live in `CauchyIO/databricks` during the transition, with `CauchyIO/azure-foundation` vending as the end state, and the legacy workspace `cauchy-dev1` is treated as a vended workspace. Deploys sign in with the Databricks-native GitHub OIDC sign-in, not an Entra app with the Azure CLI. Mail leaves through the Unity Catalog service credential `mailsender` as `noreply@cauchy.io` (technical design § Decisions, Scope and environments).

## Scope

<!-- eyebrow: Scope -->

In scope: the app, the synthetic data and its publish, the agents, the Ask page, the OKRs, the app's own state in Lakebase, personal dashboards, the daily OKR email and the dashboard refresh job, the acc workspace, and the design document set.

Out of scope: client data or any dataset that is not generated; classic clusters; write-back to the data (the app writes only its own state: findings, decisions, dashboards, schedules, runs, chat); production hardening and multi-tenancy; training material. Not built and not planned by any story: the embedded AI/BI (Lakeview) dashboard and the Genie space the brief first named; the decisions of 2026-10-19 give the app its own JSON dashboards and a model-backed Ask page instead, and whether either returns is a question for Victor (technical design § Questions for Victor).

## Sources

- Linear project P-CAU-76, its description and its twenty issues, read on 2026-10-19
- `memory-bank/PROJECT-BRIEF.md`, `memory-bank/SYSTEM-PATTERNS.md`, `memory-bank/ACTIVE-CONTEXT.md`
- `docs/demo-scenario.md`, `docs/okr/*.md`, `docs/reviews/`, `docs/research/*.md`
- `docs/TECHNICAL-DESIGN.md`, `docs/ROADMAP.md`, `docs/RUNBOOK.md`
- The acc workspace under `--profile aibi-acc`, read on 2026-10-19: the apps, catalogs, schemas, tables and credentials listed

Render: ``uv run <plugin>/skills/docs-md-to-html/scripts/md_to_html.py --brand <plugin>/brand --md docs/DESIGN.md --out docs/DESIGN.html --fragments docs/figures --eyebrow "Solution design · CauchyIO/aibi-demo-app" --footer "CauchyIO/aibi-demo-app · branch \`main\`" --footer "2026-10-20"``; the figure fragments come from the `draw-figures` project skill (`.claude/skills/draw-figures/`).
