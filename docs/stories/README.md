# Story slices

One file per Linear story, `CAU-<n>.md`, written from `TEMPLATE.md` before the first line of code
and kept with the code. A slice is the contract between the story and its implementation: the
`story-developer` agent (`.claude/agents/story-developer.md`) writes it first, implements from it,
and the `story-reviewer` agent judges the branch against it. A human doing a story by hand follows
the same file.

Slices before CAU-2158 use the repository paths of their date; `CAU-2158.md` § File plan maps the old paths to the app-folder layout.

## What a slice is

- The issue's acceptance criteria, in the issue's words, each mapped to a test or a command.
- The decisions the story serves and the sources it rests on, named, not quoted: the memory-bank
  (`memory-bank/SYSTEM-PATTERNS.md` § Decisions and § The app), the research notes under
  `docs/research/`, the OKR notes under `docs/okr/`, the expert reviews under `docs/reviews/`, the
  Linear project description and the issue's comments. When the design document set exists
  (`docs/TECHNICAL-DESIGN.md`, its own story), slices cite its sections and requirement ids instead.
- The file plan: nothing outside it changes; when it must, the slice changes first.
- The functional concerns: where the sources are silent or disagree, the evidence found, the ruling.
- The live evidence, written once after every criterion was verified on the real thing.

## The slice rule

A slice names what it relies on instead of quoting it and keeps only what is meaningful and
necessary, each thing once. About 150 lines is a guideline, not a limit; clarity is the goal.

## Lifecycle

A story passes `story-intake` before its slice is written (`CLAUDE.md` § Working rules): every
criterion reachable in-story or split into an in-story criterion and a post-deploy check, and a
criterion on generated output judged on a fixed artefact. The slice is `draft` while the developer
writes it, `agreed` when nothing in it is a guess, `implemented` when the code passes its own checks
and the review loop, `reviewed` once the story-reviewer's last round found no error, and `shipped`
when the pull request is merged. A loop that reached the three-round cap with an error still open,
or ended on a finding the developer could not act on ("to Victor": a permission, a name, a
decision), leaves the slice at `implemented` with the finding under Open questions and as an open
action. The review loop, the review trace
(`memory-bank/ACTIVE-CONTEXT.md` § Review trace) and the exceptions this repo takes from the Cauchy
standards (`memory-bank/SYSTEM-PATTERNS.md` § Standards › Exceptions) are described there, not here.
