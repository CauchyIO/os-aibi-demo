---
story: CAU-<n>
title: <the Linear title>
status: draft            # draft | agreed | implemented | reviewed | shipped; a loop that ended with a finding "to Victor" stays implemented and names it under Open questions
revision: 1
task: typescript         # typescript | python | bundle | docs | mixed
---

<!--
Slice rule: a slice names the sources it relies on instead of quoting them and keeps only what is
meaningful and necessary: the decisions it serves, the functional concerns with their evidence, the
open questions, the file plan, the test plan and the live evidence, each once. Clarity is the goal,
not a line count: about 150 lines is a guideline, not a limit. (Carried over from course-assistant;
Victor, 2026-09-30: "length is not the goal. Clarity is the goal.")

The implementation reads this file and the sections it names. What the issue, the memory-bank or a
research note already says is named, not repeated. A story too big to state clearly is split: say so
under Open questions.

Review loop: implementation, review, fix, then a review of the fix only, judged against the last
findings; repeat while anything actionable remains, and go when the reviewer finds nothing
actionable. Advisory findings never buy a round; a finding that survives three fix rounds goes to Victor.

The sections answer `CLAUDE.md` § Confidence Threshold: Goal (items 1 and 5), Acceptance (2),
File plan (3), Open questions (4).
-->

# CAU-<n> — <title>

## Goal

One sentence: what exists after this story that did not before. One more: why this is the smallest
change that meets it, and why it runs on Databricks rather than on the laptop where the two differ.

## Acceptance

Each line is a test, a command or an observable, and maps to a row of the test plan. The lines are
the issue's acceptance criteria, in the issue's words, numbered.

- [ ] AC1 …
- [ ] AC2 …

## Decisions served

The decisions this story exists for, each with the part it delivers in a few words: the rows of
`memory-bank/SYSTEM-PATTERNS.md` § Decisions, the decisions in the Linear project description and
the issue's own `## Context`, and, once `docs/TECHNICAL-DESIGN.md` exists, its requirement ids
(`R<n>`, `A<n>`). A story that serves none (tooling, a probe) says so.

## Sources

The sections this story implements, by name, not quoted: `memory-bank/SYSTEM-PATTERNS.md` § …,
`docs/research/<note>.md` § …, `docs/okr/<domain>.md` § …, `docs/reviews/<review>.md`, and, once it
exists, `docs/TECHNICAL-DESIGN.md` § …; plus the `CLAUDE.md` working rules that bind here by their
first words.

## File plan

One line per file, create or modify, with what it holds. Nothing outside this list changes. A change
to a memory-bank file names the section it touches.

| Action | Path | Holds |
|---|---|---|
| create | `server/…` | … |
| modify | `tests/…` | … |

## Test plan

| AC | Test or command | Asserts |
|---|---|---|
| AC1 | `tests/…` | … |

## Out of scope

What a reader might expect here and will not find, and where it lives instead.

## Functional concerns

Where what is built might not be what was asked: a source is silent, two sources disagree, the
platform contradicts a note. Evidence first (`CLAUDE.md` § Working rules, "Evidence before
questions"): the decision row, the section, the issue comment, the research note's cited URL, the
probe's command and output.

| Concern | Evidence | Ruling | Changes |
|---|---|---|---|

## Open questions

What needs Victor, and what of the story waits on it; "None" when empty.

## Live evidence

Two paragraphs: the worktree evidence (the commands, the screenshots or the workspace listing,
and the ports used when the defaults were busy), written before the review round so the reviewer
can check it; then, after the PR, the fresh-clone
evidence and the Linear comment that holds it.
