# aibi-demo-app

The Book Desk: a sales demo of what a custom Databricks App adds to a plain AI/BI dashboard.
It is a branded app for Cauchy Bank, a fictional Dutch retail bank (EUR). It runs over
a synthetic banking book on the same Python engine and React client. Everything in it is
synthetic: no client data appears anywhere.

Status: built for a prospect demo on 2026-10-22, on the acc workspace only. The book is a fixed
snapshot from October 2024 to September 2026, observed on 30 September 2026. It does not move with
today's date.

## What a user sees

| Surface | What it does |
|---|---|
| Domain pages | Deposits and margin, loans and credit, fraud and customers for the bank, plus primary bank and mortgages for Cauchy; every figure comes from a saved query |
| Agents and findings | Analytical agents compute what changed in the month with rules over saved SQL; Claude rewrites only the wording, under a guard that rejects any figure the rules did not produce; the findings inbox lists them |
| Ask | A plain-language question answered with the SQL that ran: curated answers, or a guarded, read-only model-written query |
| OKRs | Each domain's key results judged against rules in `src/apps/<bank>/okr.yaml` |
| My dashboards | A team of agents builds a dashboard from a question, checked by code before it is shown; the user saves it, shares it within the bank and schedules an email summary (the refresh job that sends it is CAU-2164, in progress) |
| OKR mail | A per-bank OKR summary by email from Databricks, run by hand as a job (`resources/okr_report.job.yml`) |
| AI/BI dashboard and Genie | Beside each app, Databricks' own dashboard and Genie space over the same tables (`resources/aibi.yml`) |

The walk-through for a demo is `docs/demo-scenario.md`; the solution overview is `docs/DESIGN.md`.

## How it fits together

```
src/bankgen ─► Parquet ─► publish ─► Unity Catalog ─► serverless SQL warehouse ─┬─► saved queries ─► pages, agents, OKRs, dashboards
                                                                                └─► Ask: guarded model SQL ─► answer with its SQL
src/apps/<bank>/ (declaration) ──► src/bookdesk (engine) + src/ui (shell) ──► one Databricks App per bank, state in Lakebase
```

- **The data:** the generator writes the book locally. `scripts/publish_data.py` publishes it to the
  catalog `book_desk_cauchy`, and the app reads it on a serverless SQL warehouse
  as the signed-in user.
- **The app's state:** findings, dashboards and schedules live in Lakebase Postgres. The app never
  writes to the lakehouse.
- **On the laptop:** the same app runs over DuckDB files.
- **The design:** `docs/TECHNICAL-DESIGN.md` is the source of truth; its figures are under
  `docs/figures/`.

## Repository layout

| Path | Holds |
|---|---|
| `src/apps/<bank>/` | One bank's app: `app.yaml`, `profile.json`, `okr.yaml`, its agents, Ask questions, queries, AI/BI files and client skin |
| `src/bookdesk/` | The shared Python engine (FastAPI): agents, the dashboard team, Ask, OKRs, the query runner, state, the mail adapter |
| `src/ui/` | The shared React client (AppKit UI components); the client tooling (`package.json`) sits in `src/` |
| `src/bankgen/` | The synthetic-data generator, its own uv project |
| `src/jobs/` | Job entry points: the OKR report and the mail sender |
| `config/queries/` | The saved SQL every bank shares; one file per query, the filename is the key |
| `databricks.yml`, `resources/` | The Databricks Asset Bundle: one target, `acc` |
| `scripts/` | Build, publish, workspace setup and check scripts (`scripts/README.md`) |
| `tests/` | pytest, mirroring `src/` |
| `docs/` | The design set, stories, research notes, OKRs, expert reviews |
| `memory-bank/` | Project brief, system patterns, active context |

## Run it locally

You need Node.js 24 (`src/.nvmrc`), `uv`, and Python 3.11 (`.python-version`); the generator brings
its own Python 3.12. The full steps are in `docs/RUNBOOK.md` § Local setup.

```bash
uvx pre-commit install --install-hooks
uv sync                                   # the engine
(cd src/bankgen && uv run bankgen all)    # the synthetic book: data/out/, one DuckDB file per bank
(cd src && npm ci && npm run dev)         # API on 8000, Cauchy Bank's client on 5176
```

- **Without a model:** the app runs with no model. The agents keep their rules text and Ask
  answers the curated questions.
- **With Claude:** set `MODEL_PROVIDER=databricks` and `DATABRICKS_CONFIG_PROFILE=<your acc
  profile>` (in the environment or a `.env` at the root) to call `system.ai.claude-sonnet-5-5`
  through Unity Gateway as you, as the deployed apps do (CAU-2386); or put `ANTHROPIC_API_KEY` in
  `.env` for the Anthropic API. The file is gitignored; never commit a key.

## Checks

The same checks run in CI (`.github/workflows/ci.yml`).

```bash
(cd src && npm run lint && npm run typecheck && npm run build && MODEL_PROVIDER=none npm test)
MODEL_PROVIDER=none uv run pytest          # at the root
(cd src/bankgen && uv run pytest -m unit)
uvx pre-commit run --all-files
npm run screenshots                        # in src/, with the dev servers up: every page in Chrome
```

## Deploy to acc

The bundle deploys the three apps, their Lakebase state, the AI/BI dashboards and Genie spaces, the
trace experiments and the mail jobs to the acc workspace. Pass the profile explicitly on every
command; nothing in the repo picks one.

```bash
(cd src && npm ci) && uv run scripts/build_apps.py
databricks bundle validate -t acc --profile <PROFILE>
databricks bundle deploy -t acc --profile <PROFILE>
databricks bundle run book_desk_cauchy -t acc --profile <PROFILE>
```

`docs/RUNBOOK.md` holds the rest:
- the first deploy and the workspace setup (`scripts/setup_acc.py`);
- the data publish;
- the email jobs and their grants;
- traces, restarts, secret rotation and rollback.

The apps are stopped by default; start them for a demo and stop them afterwards.

## Documents

| Question | Go to |
|---|---|
| What is the demo for, and what is out of scope? | `docs/DESIGN.md`, `memory-bank/PROJECT-BRIEF.md` |
| How is it built, and how does data move? | `docs/TECHNICAL-DESIGN.md` |
| Which stories remain? | `docs/ROADMAP.md` |
| How is it deployed and operated? | `docs/RUNBOOK.md` |
| What does a story deliver? | `docs/stories/` |
| What do the platform docs say? | `docs/research/` |
| What are each bank's OKRs? | `docs/okr/` |
| What did the expert panel ask for? | `docs/reviews/` |
| What is in flight now? | `memory-bank/ACTIVE-CONTEXT.md` |
| How do Claude Code agents work in this repo? | `CLAUDE.md` |

Work is tracked in Linear (team CAU).
