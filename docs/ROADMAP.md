# Book Desk Roadmap

The stories of the Linear project as tasks, each with its scope, size, dependencies and phase: the list, then the plan in five phases. Every task is a Linear story; its state lives in Linear.

| | |
|---|---|
| **Status** | Revision 2 (CAU-2194). The State column copies Linear as it was on 2026-10-20 at 12:37 UTC; the stories' bodies are the specification, `docs/stories/CAU-<n>.md` the slice of each story once it starts. Revision 1 (CAU-2157) copied Linear on 2026-10-19 at 21:30 UTC |
| **Date** | 2026-10-20 |
| **Author** | Victor Kuznetsov, with Claude Code |
| **Rests on** | The project P-CAU-76 and its thirty-five issues with their relations; `docs/TECHNICAL-DESIGN.md` revision 2; the project's target date 2026-10-21 and the demo of Thursday 2026-10-22 (CAU-2164, CAU-2175, CAU-2184) |

## Summary

Thirty-five stories: twenty-five are done, five are in review, one is in progress, four wait. The done ones built the local app, the research, the development workflow, the OKRs, the Python port, the acc workspace, the data publish, the bundle, the mail adapter, the daily OKR email, the dashboard storage, the senior analytical agent and the My dashboards pages, the one-folder-per-bank layout, the AI/BI dashboards and Genie spaces, the data dictionary in Unity Catalog, the agents' traces in Unity Catalog, and the fixes of the round-three screen reviews and of the as-of rule. In review: the four-agent dashboard team (CAU-2184), the query and label refinements (CAU-2189), the closing of a finding thread whose condition no longer fires (CAU-2195), closed accounts brought to zero (CAU-2196) and this revision (CAU-2194). In progress: the fixes of the round-five reviews on acc and the 2026 rate hikes in the book (CAU-2197). Waiting: the deploy identity that lets `main` deploy itself (CAU-2179), the dashboard refresh job, now blocked by it (CAU-2164), the parent of the dashboard stories (CAU-2156), and report memory after the demo (CAU-2175). The project's closing condition (the app on acc with on-behalf-of authorization, the daily OKR email and the dashboard refresh job running from Databricks, the design set current) needs CAU-2179 and CAU-2164 at least, and the mail jobs deployed with their sender's grants (CAU-2211).

## Tasks

<!-- eyebrow: Backlog -->

<!-- tiles: Stories = 35 | Done = 25 | In review = 5 | In flight = 1 | Target = 2026-10-21 -->

One line per story. Size is this roadmap's estimate, since no story carries a Linear estimate: S half a day, M a day, L two to three days. "Depends on" lists the story's `blockedBy` relations in Linear, plus a dependency outside the project where one gates it. The phase is a column of the plan below; State is Linear's, with In flight for In Progress.

| Key | Task | Scope | Size | Depends on | Phase | State |
|---|---|---|---|---|---|---|
| CAU-2150 | Build the local Book Desk app | Synthetic data, two bank brands, seven agents, model-backed Ask, the findings inbox, the screen reviews | L | none | 1 | Done |
| CAU-2151 | Research the current docs per stack | Seven notes under `docs/research/` with citations and open questions | M | none | 1 | Done |
| CAU-2152 | Carry over the course-assistant development workflow | Slices, `story-developer` and `story-reviewer`, the review trace | S | none | 1 | Done |
| CAU-2153 | Write OKRs per domain | `docs/okr/`, `src/apps/<bank>/okr.yaml`, the OKR pages, the expert reviews | L | CAU-2152 | 1 | Done |
| CAU-2165 | Port the server and the agents to Python | `src/bookdesk/` FastAPI, agents on `ResponsesAgent`, the client kept, one model call from a serverless job on acc | L | CAU-2152 | 2 | Done |
| CAU-2172 | Prepare the acc workspace | The two catalogs, `secrets` schemas, the key as a UC secret, the grants (`scripts/setup_acc.py`) | M | none | 2 | Done |
| CAU-2160 | Publish the synthetic data | `scripts/publish_data.py`: volume upload, CTAS from Parquet, views, counts | M | CAU-2172, CAU-2159, CAU-2152 | 2 | Done |
| CAU-2159 | Set up the promotion pipeline | The bundle with one target `acc`, two apps, on-behalf-of, `ci.yml`, `deploy.yml`, the Lakebase project scaled to zero (PR #14), the apps stopped by default (PR #15) | L | CAU-2172, CAU-2158, CAU-2152 | 2 | Done |
| CAU-2154 | Send Book Desk mail through the estate identity | `src/bookdesk/adapters/graph_mail.py`, `src/jobs/send_mail.py`, the mail smoke job; the two live criteria wait for `mailsender` | M | `CauchyIO/databricks` PR #9 for its live criteria | 2 | Done |
| CAU-2173 | Port the OKR module to Python | `src/bookdesk/okr/`, the parity test, the last TypeScript server code removed | M | CAU-2165, CAU-2153 | 2 | Done |
| CAU-2157 | Write the design document set | `docs/DESIGN.md`, `TECHNICAL-DESIGN.md`, `ROADMAP.md`, `RUNBOOK.md`, the figures and their script | M | CAU-2151, CAU-2152 | 3 | Done |
| CAU-2179 | Declare the deploy identity in `CauchyIO/databricks` | `sp-deploy-aibi-demo`, its assignment, `CauchyAdmin`, the federation policy for `main`; `deploy.yml` and `ci.yml` to `main` only; § Deploy without a manual identity step | M | An account admin to apply the root | 3 | Backlog |
| CAU-2158 | Reorganise the repo | One app folder per bank over a shared engine: `src/apps/<bank>/`, `src/bookdesk/`, `src/ui/`, `src/jobs/`, `src/bankgen/`, `scripts/build_apps.py` | M | CAU-2173, CAU-2165, CAU-2151, CAU-2152 | 3 | Done |
| CAU-2181 | Run the Postgres state tests in CI | A throwaway Postgres 17 service container in `ci.yml` for the state store's tests | S | CAU-2158 | 3 | Done |
| CAU-2182 | Repoint the older documents to the app-folder layout | The living documents on the new paths, the historical ones marked, Victor's open-action decisions recorded | S | none | 3 | Done |
| CAU-2185 | Describe the catalog in Unity Catalog | `src/bankgen/dictionary.py`: table and column comments in DuckDB and Unity Catalog, informational keys | M | none | 3 | Done |
| CAU-2186 | Trace the deployed apps' agents in MLflow | One experiment per bank in the bundle, `bank`, `agent` and user tags on every trace | M | none | 3 | Done |
| CAU-2190 | Store the agents' traces in Unity Catalog | A `traces` schema per bank, the experiments bound to it, the app principals' table grants; hotfix PR #31 grants the schemas to account groups only | S | none | 3 | Done |
| CAU-2194 | Bring the roadmap, design and OKR notes up to date | This revision, `docs/TECHNICAL-DESIGN.md` revision 2 and its figures, the OKR notes re-read from the regenerated book | S | none | 3 | In Review |
| CAU-2155 | Send a daily OKR summary per domain by email | One HTML email per bank per day from a serverless job, the narrative under the number guard, through `mailsender`; the job is in the bundle, run as the managed sender (CAU-2211) | L | CAU-2173, CAU-2165, CAU-2153, CAU-2154, CAU-2152; `mailsender` for its live criteria | 4 | Done |
| CAU-2156 | Scheduled agents and personal dashboards | The parent: closes when its sub-issues are done and the flow is shown on acc | none of its own | CAU-2152 | 4 | Backlog |
| CAU-2161 | Design the dashboard artefact, its storage and sharing | The specification schema with its `context` section, the storage seam with a Postgres driver on Lakebase, the findings store behind it | L | CAU-2165 | 4 | Done |
| CAU-2162 | Build the senior analytical agent | A `ResponsesAgent` with domain sub-agents that writes a dashboard specification, guarded SQL, MLflow traces | L | CAU-2165; CAU-2161 for the schema | 4 | Done |
| CAU-2163 | Add the My dashboards pages | Create, edit, save, schedule ("Schedule the interpretation"), share within the bank | L | CAU-2161, CAU-2162 (the bodies; no `blockedBy` in Linear) | 4 | Done |
| CAU-2184 | Build dashboards with a team of four agents | Interpreter, SQL engineer, designer and reviewer in a loop in code, a build in the background with live status lines | L | CAU-2162, CAU-2163 | 4 | In Review |
| CAU-2164 | Schedule the refresh job | Hourly serverless job: due schedules, re-run tiles, interpret under the number guard, email through `mailsender` | L | CAU-2179; CAU-2161, CAU-2155 (shared renderer and adapter, both done) | 4 | Backlog |
| CAU-2180 | Fix what the round-three screen reviews found | The screens, the findings' wording and the as-of rule for account openings, before the Thursday demo | L | none | 4 | Done |
| CAU-2183 | Declare an AI/BI dashboard and a Genie space per bank | `src/apps/<bank>/aibi/`, `resources/aibi.yml`, `scripts/build_aibi.py`; the first deploy is the session's (OA-095) | M | none | 4 | Done |
| CAU-2187 | List every bank an outflow customer moved money to | `outflow_customers` lists all the banks per customer, largest first | S | none | 4 | Done |
| CAU-2188 | Apply the as-of rule to loan outcomes and fraud cases | Loans and fraud cases observed at the window end, Cauchy Bank's June phishing wave actionable again | M | none | 4 | Done |
| CAU-2189 | Add the query refinements and label fixes | What the reviews of CAU-2163 and CAU-2187 asked for in the queries and the labels | M | none | 4 | In Review |
| CAU-2195 | Close a finding's thread when its condition no longer fires | The inbox holds only live issues | M | none | 4 | In Review |
| CAU-2196 | Bring a closed account's balance to zero in its closing month | The closing payout leaves the book, outside net flow as an opening balance is; the baselines refreshed | M | none | 4 | In Review |
| CAU-2197 | Fix what the round-five reviews on acc found | The OKR headline against its glide line, story-event texts, the 2026 policy-rate hikes in the book, one mortgage horizon | L | none | 4 | In flight |
| CAU-2175 | Add report memory, time travel and KPI comparison | Stored interpretations, a run picker, deltas against the previous run | M | CAU-2164 | 5 | Backlog |

Relations that differ from the bodies: CAU-2159 was done while its blocker CAU-2158 waited (the bundle was built on the old layout and CAU-2158 moved it); CAU-2163 carries no `blockedBy` in Linear although its body reads the design and the agent first; and CAU-2164's blockers in Linear are now CAU-2179 alone, its two design dependencies being done. The Depends on column follows the bodies where they differ.

## Plan

<!-- eyebrow: Phases -->

| Phase | When | Ends with |
|---|---|---|
| 1 · Local app and method | 2026-10-13 to 2026-10-19 | The app on the laptop, the research, the workflow, the OKRs |
| 2 · Python and acc | 2026-10-19 | `src/bookdesk/` on `main`, the data on acc, the bundle, the mail adapter |
| 3 · Design, layout and platform | 2026-10-19 to 2026-10-21 | This document set kept current (CAU-2194); the layout (CAU-2158); the data dictionary and the traces in Unity Catalog; `main` deploying itself (CAU-2179) |
| 4 · Demo features | 2026-10-19 to 2026-10-22 | The OKR email, the dashboards built by the agent team and the AI/BI surfaces on acc, the screens and the book fixed for the demo of Thursday 2026-10-22 |
| 5 · After the demo | from 2026-10-23 | Report memory and comparison (CAU-2175) |

| Stream | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| App and agents | **CAU-2150** | **CAU-2165**, **CAU-2173** | **CAU-2158** | **CAU-2180**, **CAU-2187**, **CAU-2188**, **CAU-2189**, **CAU-2195**, **CAU-2196**, **CAU-2197** | |
| Workspace and pipeline | | **CAU-2172**, **CAU-2160**, **CAU-2159** | **CAU-2179**, **CAU-2181**, **CAU-2185**, **CAU-2186**, **CAU-2190** | **CAU-2183** | |
| Email | | **CAU-2154** | | **CAU-2155** | |
| Dashboards | | | | **CAU-2156**: **CAU-2161**, **CAU-2162**, **CAU-2163**, **CAU-2184**, **CAU-2164** | **CAU-2175** |
| Content and method | **CAU-2151**, **CAU-2152**, **CAU-2153** | | **CAU-2157**, **CAU-2182**, **CAU-2194** | | |

## Risks to the order

<!-- eyebrow: Risks -->

| Risk | Effect | What reduces it |
|---|---|---|
| The mail jobs' run-as principal, the managed sender `aibi-demo-mail-sender-acc` (declared in `CauchyIO/databricks`, per PR #2's `docs/mail-eastus.md`; `mailsender` by PR #9, applied on 2026-10-20), holds no grant on the bank catalogs, the warehouse or the bundle's files until `scripts/setup_acc.py --job-principal --apply` runs after the deploy (CAU-2211) | CAU-2155's and CAU-2154's live criteria, CAU-2211's two test sends, CAU-2164's mail and the closing condition wait for the deploy and that grant | The three jobs are in the bundle (CAU-2211); the grant step and the two runs are `docs/RUNBOOK.md` § Email; the adapter writes the mail under `data/out/mail/` on a laptop |
| The deploy identity needs an account admin and a decision on who writes the repository variables (CAU-2179 open questions) | `main` does not deploy itself; Victor deploys by hand; CAU-2164 is blocked by it in Linear | The hand deploy is documented (`docs/RUNBOOK.md` § Deploy); CAU-2179 is the only identity step left |
| The session's deploys after the merges are pending (OA-095, OA-126) | The AI/BI dashboards, the Genie spaces and the traces in Unity Catalog are declared on `main` but not yet checked on acc | `docs/RUNBOOK.md` § AI/BI dashboard and Genie space and § Traces hold the steps; the apps stay stopped between checks |
| CAU-2184, CAU-2189, CAU-2195, CAU-2196 and CAU-2197 run in parallel over shared files (the dashboard pages, the findings store, the queries, the generator, `okr.yaml`, the register) | Merge conflicts and fixture refreshes on whichever lands last | Each edits only its own lines; the merging session rebases and re-records the fixtures |
| OKR evaluation over the XXS warehouse takes minutes (OA-048) | A domain page and the OKR email run slowly on acc | A cache or month-column queries before the demo |

## Sources

- The Linear project P-CAU-76 and its thirty-five issues, with their relations and states, read on 2026-10-20 at 12:37 UTC
- `docs/TECHNICAL-DESIGN.md` revision 2; `memory-bank/ACTIVE-CONTEXT.md` § Open actions
- aibi-demo-app PRs #14 to #31 (merged); `CauchyIO/databricks` PR #9 (merged 2026-10-20), read on 2026-10-20

Render: ``uv run <plugin>/skills/docs-md-to-html/scripts/md_to_html.py --brand <plugin>/brand --md docs/ROADMAP.md --out docs/ROADMAP.html --eyebrow "Roadmap · CauchyIO/aibi-demo-app" --footer "CauchyIO/aibi-demo-app · branch \`main\`" --footer "2026-10-20"``.
