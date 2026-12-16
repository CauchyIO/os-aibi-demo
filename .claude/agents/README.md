# Agents

Two kinds live here: the development workflow (one story per agent, from a slice) and the expert
review panel that judges what the app shows.

## Development workflow

| Agent | Does |
|---|---|
| `story-intake` | Read-only judgement of a Linear story before work starts: per acceptance criterion, whether the developer can verify it within its permissions (else the split into an in-story criterion and a post-deploy check), whether a criterion on generated output names a fixed artefact, and whether the story fits the three-round review cap. Returns `ready` or `rework` with the proposed rewording. Changes nothing |
| `story-developer` | Implements one Linear story end to end in its own worktree from `docs/stories/CAU-<n>.md`: slice, implementation, checks, the review loop with `story-reviewer`, the review-trace row, the PR against the base branch it was given, live verification of every acceptance criterion, the evidence on the issue. Invoke with the key, the base branch, the worktree path and the attribution lines; never for a story that needs Victor's answer first |
| `story-reviewer` | Read-only review of a story branch against its slice and `CLAUDE.md`: re-runs the build, the tests and pre-commit, diffs against the file plan, reads for the repo's rules, returns a verdict with actionable and advisory findings. Changes nothing |

The loop, the slice rule and the exceptions they rely on are `CLAUDE.md` § Working rules,
`docs/stories/README.md` and `memory-bank/SYSTEM-PATTERNS.md` § Standards › Exceptions.

## Expert review panel

Five banking practitioners, one per scenario domain the app addresses. Each is a critical user of
the platform: they read the bank's context first (`memory-bank/`, `docs/demo-scenario.md`, the
bank's profile under `src/bankgen/profiles/` and `src/apps/<bank>/profile.json`), refresh their sector knowledge with current
sources, then judge the outputs they are given (finding reports, Genie answers, page queries) on
one question: would this change what the bank does next week, and is it right?

| Agent | Domain | Judges |
|---|---|---|
| `bank-expert-treasury` | Asset-liability management, deposit pricing, net interest margin | deposit outflow, rate gap, CD repricing, noninterest-bearing share |
| `bank-expert-credit` | Credit risk, commercial real estate, acquired portfolios | acquired-book delinquency, maturity wall, charge-off forecasts |
| `bank-expert-fraud` | Fraud and financial-crime operations | fraud wave detection, Positive Pay, phishing on new accounts |
| `bank-expert-retail` | Retail product, customer strategy, intermediary distribution | primary-bank conversion, cross-sell, payment-account adoption, insurance |
| `bank-expert-mortgage` | Dutch mortgages, affordability, energy transition | interest-only cohort, energy labels, NHG, green upsell |
| `bank-ceo` | The bank's chief executive | whether the panel's feedback leads to a rational decision; ranks the fixes |
| `frontend-design-critic` | Design lead | the screens against the frontend-design skill and the Cauchy front-end standard: identity, type, layout, copy, charts, responsiveness |
| `data-app-integrity-critic` | Data-app reviewer | the screens against the Databricks app-design references: message titles, honest scales, states, provenance, Genie trust; verifies numbers against the DuckDB files |

In the development workflow the panel is the business user: `story-developer` runs the matching
persona on any story that changes what a domain shows or says, and `bank-ceo` when more than one
domain changes (`CLAUDE.md` § Working rules). Each persona reads the OKR note of its domain under
`docs/okr/` first and judges the artefact against the objective, the key results and the impediments.

The two critics review the app itself rather than its findings: run `npm run screenshots` in `src/` (dev
server up) to produce `data/out/screenshots/`, then give each critic that directory and
the client source (`src/ui/`, `src/apps/<bank>/ui/`). Their first reviews are in `docs/reviews/frontend-design.md` and
`docs/reviews/data-app-integrity.md`.

Invoke them from a session with the Agent tool, `subagent_type: "bank-expert-<domain>"`, giving
the bank (`cauchy`), the artefact paths to judge, and what decision the artefact claims to
support. They return structured feedback: verdict, the three things that most reduce the value,
what a practitioner would need added, and concrete changes to thresholds, narrative or data.
