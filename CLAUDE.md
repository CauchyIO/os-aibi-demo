# aibi-demo-app

The Book Desk: a sales demo for Cauchy Bank (NL, EUR), a fictional bank: a branded Databricks
App over a synthetic banking book, with analytical agents, a findings inbox, a
natural-language Ask surface, and (in progress) scheduled agents, personal dashboards and a daily
OKR email. Read `memory-bank/PROJECT-BRIEF.md` before changing anything here; it says what the demo
is for and what is out of scope.

## Confidence Threshold — CRITICAL RULE

Confidence is a checklist, not a number: a model cannot report a calibrated probability, so
"I am 95% confident" proves nothing. Before changing code, a contract or a resource, answer all
five items, each with a citation (a memory-bank section, a research note under `docs/research/`,
the story slice in `docs/stories/`, the Linear story, or, once it exists, a section of
`docs/TECHNICAL-DESIGN.md`). An answer you cannot cite is not an answer: stop and ask the user.

1. **Goal** — what the change must achieve, in one sentence.
2. **Acceptance** — how you will know it is done: a test, a command, a screenshot, an observable in the workspace.
3. **Components** — which files, queries, tables, resources and identities it touches, and which it must not.
4. **Dependencies** — what it needs that does not exist yet (an answer from Victor, a secret, a catalog, a mailbox).
5. **Satisfiable and proportionate** — the acceptance criterion can be met with serverless compute and synthetic data, it runs on Databricks rather than the laptop where the two differ, and the change is the smallest that meets it.

In a story, the slice answers the five: its Goal (with one line on item 5), Acceptance, File plan
and Open questions, each citing the source it rests on.

**Non-negotiable areas:** the SQL contract under `config/queries/` (one file per query, the
filename is the key; a bank's own under `src/apps/<bank>/queries/`), the bank profiles in
`src/apps/<bank>/profile.json`, the bundle and its identities,
authentication and on-behalf-of authorization, and anything that creates or changes a resource in
the acc workspace. For these, all five items are cited **and** the user has said go in this
conversation.

## Working rules

- **Databricks work goes through the skills.** Load `databricks-core` first, then `databricks-apps`
  (and `databricks-app-design` for any screen that shows data). Pass `--profile <PROFILE>` to
  every Databricks command; never pick a profile for the user. `aibi-acc` is the acc workspace and
  is used only when the story names it.
- **Serverless only, synthetic data only.** No classic cluster, no client data, anywhere.
- **Never deploy without being asked.** `databricks apps deploy` and `databricks bundle deploy`
  are outward-facing acts; `bundle validate` is not.
- **Databricks over local.** Where two designs are possible, the one that runs on Databricks
  wins over the one that runs on the laptop; the laptop is for development only (Victor,
  2026-10-19: "always choose Databricks over local"). Everything on Databricks is Python (the
  Linear project description holds the decisions of 2026-10-19).
- **Secrets never pass through the repo, a log, a comment or a report.** Locally the model key is
  in `.env` (ignored, `chmod 600`); on Databricks secrets are Unity Catalog secrets, never legacy
  scopes. Tests run with `MODEL_PROVIDER=none`.
- **SQL lives in saved query files.** One file per query with `-- @param` annotations: the queries
  every bank shares in `config/queries/`, a bank's own in `src/apps/<bank>/queries/`; every page
  query exists first as a fixture in `src/bankgen/fixtures.py`. The wire types are written by hand
  in `src/ui/types/` with their pydantic twins in `src/bookdesk/api_types.py`; FastAPI publishes its
  OpenAPI at `/api/openapi.json` (nothing is generated since the Python port).
- **Banks are folders, not branches.** What makes a bank's product lives in `src/apps/<bank>/` and
  is declared there (profile, agents, Ask questions, OKRs, queries, skin, navigation, pages); the
  engine (`src/bookdesk/`, `src/ui/`) never tests a bank's key (CAU-2158; `tests/apps/` holds it).
- **Lint is Biome, check only** (`npm run lint` in `src/`, `FRONTEND.md` § 10); the type check is
  `npm run typecheck`; neither rewrites a file in a verify step. The client tooling lives in `src/`
  (`package.json`, `node_modules`): run npm there.
- **Check the AppKit docs, not memory** for the `@databricks/appkit-ui` components the client uses:
  `npx @databricks/appkit docs` (in `src/`) is their API source of truth.
- **A story is implemented by the `story-developer` agent**, one story per agent, in its own
  worktree, from the key and the base branch; the session orchestrates and reads the reports. The
  agent follows the steps below; a human doing a story by hand follows the same ones.
- **A story starts with its slice**: `docs/stories/CAU-<n>.md` from `docs/stories/TEMPLATE.md`.
  The implementation is written from the slice; if the slice has to be guessed around, fix the
  slice. Slice rule: a slice names the sources it relies on instead of quoting them and keeps only
  what is meaningful and necessary, each once; about 150 lines is a guideline, not a limit.
- **Evidence before questions**, in stories and in design changes alike: a functional concern is
  first checked against the issue and its comments, the Linear project description,
  `memory-bank/SYSTEM-PATTERNS.md` § Decisions, the research note for the stack under
  `docs/research/` and the URL it cites, and the
  platform's current documentation through the skills. Evidence decides; without it the platform's
  documented practice is followed and the question stays open to Victor. Every slice names the
  decisions it serves.
- **A story passes intake before it starts** (Victor, 2026-10-20): the `story-intake` agent reads
  the issue and judges, per acceptance criterion, whether the developer can verify it within its
  permissions (no deploy, read-only on acc unless the prompt says otherwise), and splits any that
  cannot into an in-story criterion and a post-deploy check for the session; a criterion judged
  on generated output (a model's text, a recorded build) must name the fixed artefact it is judged
  on; and the story must fit the three-round review cap. A story that fails intake goes back to
  Victor with the proposed rewording before any work starts.
- **Review loop, at most three rounds** (Victor, 2026-10-20): implementation, review, fix, then a
  review of the fix only, judged against the last findings. Every finding is an **error** (a wrong figure, a page or text that contradicts the data, a broken state, a failed check, an acceptance criterion not met, a breach of a working rule or a non-negotiable area) or **cosmetic** (wording, layout taste, polish, model-written text that is not false). Only errors buy another round; a round that finds no error is a pass. A story gets at most
  three review rounds, the `story-reviewer`, the screen critics and the personas counted together,
  counted from the story's start: a scope change, a merge from `main` or a finding the last fix
  exposed opens no new count (Victor, 2026-10-21). A scope change after the cap is implemented and
  checked but not reviewed again. After the third the developer stops fixing and asks a human: which acceptance criteria are met
  and with what evidence, which are blocked and why (a fault it could not fix, or a criterion it
  cannot meet within its permissions), and what it needs to finish. Cosmetic findings and
  advisories not applied become open actions in `memory-bank/ACTIVE-CONTEXT.md` or a comment on
  the Linear story they concern.
- **Generated output is judged on a fixed artefact.** A criterion about what a model writes (a
  dashboard, a narrative, an answer) is judged on recordings made once per story and made again
  only when the agents' contract changes, never after each fix; what reviewers find in the model's
  wording beyond errors goes to a quality backlog, not into the gate.
- **The expert panel is the business user.** A story that changes what a domain shows or says is
  judged once by the matching `bank-expert-*` persona (and by `bank-ceo` across domains) before
  the PR, as a reader who would act on it; the two screen critics judge any screen. Their
  must-fixes that are errors are actionable in the review loop; the rest become open actions.
- **Before raising the PR**, add the story's row to `memory-bank/ACTIVE-CONTEXT.md` § Review trace.
- **A story is done only when every acceptance criterion is verified live**, in its own words: a
  fresh clone running the AC commands, screenshots from real Chrome for a screen (`npm run
  screenshots`, then look at the images), the observable in the workspace under the named profile
  for anything on Databricks; the evidence goes on the Linear issue (boxes ticked, a comment) and
  in the slice before the issue moves to In Review.
- **Package versions**: the latest stable version that introduces no conflict; code that runs on
  Databricks takes the package versions of the latest serverless environment version; AppKit
  versions are whatever the template sets. Runtime pins are exact; lockfiles are committed.
- **Git**: branches come from Linear (`/cauchy:linear-start-story`), commits are Conventional
  Commits with the key at the end of the subject (`fix: give Mortgages the house icon
  (CAU-2150)`), nothing is committed to `main`, and the pre-commit hooks (hygiene baseline,
  Conventional Commits, Biome, tsc, vitest on the staged scope, ruff, mypy) pass locally before every
  push. The three exceptions this repo records against the Cauchy standards (the agent-opened
  pull request merged with a merge commit, the attribution lines on every commit and PR, fallback
  by design where the memory-bank names it) are `memory-bank/SYSTEM-PATTERNS.md` § Standards ›
  Exceptions. Outside the story workflow, PRs are raised with `/cauchy:git-raise-pr` and only
  when asked.

### Where to find what

| Question | Go to |
|---|---|
| What is this demo for, and what is out of scope? | `docs/DESIGN.md` (the solution overview); `memory-bank/PROJECT-BRIEF.md` |
| How is the app built, and how does data move through it? | `docs/TECHNICAL-DESIGN.md` (the source of truth, with its figures under `docs/figures/`); `memory-bank/SYSTEM-PATTERNS.md` § The app as built |
| What is the toolchain, and how do I run it locally? | `memory-bank/SYSTEM-PATTERNS.md` § Toolchain, § Local setup; `README.md` |
| Which decisions are already made, and why? | `docs/TECHNICAL-DESIGN.md` § Decisions; `memory-bank/SYSTEM-PATTERNS.md` § Decisions; the Linear project description for 2026-10-19 |
| Which stories remain, in which order? | `docs/ROADMAP.md` |
| How is it deployed and operated (deploy, email, restarts, secret rotation, data rebuild, local setup)? | `docs/RUNBOOK.md` |
| How are the design figures redrawn? | the `draw-figures` project skill (`.claude/skills/draw-figures/`) |
| Which standards bind, and which exceptions are recorded? | `memory-bank/SYSTEM-PATTERNS.md` § Standards |
| What is in flight, what is at risk, and what was promised but not ticketed? | `memory-bank/ACTIVE-CONTEXT.md` |
| How did the last stories review, and what did the reviewer cost? | `memory-bank/ACTIVE-CONTEXT.md` § Review trace |
| What must this story deliver, against which sources, with which tests? | `docs/stories/CAU-<n>.md`; `docs/stories/README.md` |
| What do the platform docs say today about each stack we use? | `docs/research/` (one note per stack, claims with URLs) |
| What are the OKRs per domain? | `src/apps/cauchy/okr.yaml`; `docs/demo-scenario.md` § The OKR act |
| How does the local app move to Databricks? | `docs/TECHNICAL-DESIGN.md` § The bundle and the promotion pipeline (`docs/migration.md` is superseded there) |
| Which Linear team, project and branch format apply? | `.claude/project-config.json` |
| Company coding standards (front-end, web, Python, DevOps, naming, style) | `/cauchy:docs-standards` |
| How is a bank's app built, packaged and deployed? | `docs/TECHNICAL-DESIGN.md` § Repository layout, § The bundle and the promotion pipeline; the `databricks-apps-python` skill; `npx @databricks/appkit docs` for the client's components |
| Which files must never enter the repo? | `.pre-commit-config.yaml` (the Cauchy hygiene baseline) |

## Repo layout

One app folder per bank over a shared engine, in the Databricks bundle layout (CAU-2158).

| Path | Holds |
|---|---|
| `CLAUDE.md` | This file: the working rules and the routing table |
| `memory-bank/` | Project brief, system patterns (with § Standards) and active context (snapshot, risks, review trace, open actions) |
| `.claude/` | `project-config.json` (Linear identity, branch and PR formats), `settings.json` (pins the `cauchy` plugin), `agents/` (`story-developer`, `story-reviewer`, the expert panel and the two screen critics; `README.md` lists them), `skills/draw-figures/` |
| `.claudeignore`, `.gitignore`, `.pre-commit-config.yaml` | What stays out of Claude's context, out of git, and out of the index |
| `databricks.yml`, `resources/` | The bundle: one target `acc`; `apps.yml` (the app, source `src/apps/cauchy`), `lakebase.yml`, `aibi.yml`, `experiments.yml`, and the mail jobs `mail_smoke.job.yml` and `okr_report.job.yml` (run by hand as the managed mail sender, CAU-2211) |
| `pyproject.toml`, `uv.lock`, `.python-version` | The engine's Python project (3.11); its wheel packages `src/bookdesk` with `config/queries` inside |
| `src/bookdesk/` | The shared Python engine: the FastAPI app factory, `banks.py` (a bank's declaration, read from its folder), `agents/` (engine and the three shared agents), `okr/`, `data/` (the query runner), `model/`, `genie/`, `state/`, `dashboards/`, `routes/`, `adapters/graph_mail.py` |
| `src/ui/` | The shared React client: the shell (`app.tsx`, `render.tsx`), `components/`, `pages/` (the page shells), `hooks/`, `lib/`, `types/` (the wire types), `index.css` (the shared tokens) |
| `src/apps/<bank>/` | One bank's app: `app.yaml`, `profile.json`, `okr.yaml`, `agents.py`, `ask.py`, `queries/`, `ui/` (`index.html`, `main.tsx`, `bank.tsx` with its navigation and routes, `skin.css`, `brand.tsx`, `panels/`, `pages/`, `public/`); `dist/`, `wheels/` and `requirements.txt` are built (`scripts/build_apps.py`) and ignored |
| `src/jobs/` | Thin job entry points: `send_mail.py`, `okr_report.py` |
| `src/bankgen/` | The synthetic-data generator, its own uv project (Python 3.12), with its per-bank profiles; output under `data/out/` (ignored) |
| `src/package.json`, `src/tsconfig.json`, `src/biome.json`, `src/vite.config.ts`, `src/vitest.config.ts`, `src/.nvmrc` | The client tooling, beside the client sources |
| `config/queries/` | The saved queries every bank shares; the filename is the query key |
| `tests/` | pytest mirroring `src/`: `bookdesk/`, `apps/`, `jobs/`, `bankgen/` (run in the generator's project), `fixtures/` |
| `scripts/` | `build_apps.py`, `setup_acc.py`, `setup_acc_apps.py`, `publish_data.py`, `screenshots.mjs`, `qualify-queries.mjs`, their tests under `scripts/tests/` |
| `docs/` | The design set (`DESIGN.md`, `TECHNICAL-DESIGN.md`, `ROADMAP.md`, `RUNBOOK.md`), `stories/` (the template), `research/`, `figures/`, `demo-scenario.md`, `migration.md` |
| `data/out/` | Ignored: the DuckDB files, the app state, the reports, the mail, the screenshots |
