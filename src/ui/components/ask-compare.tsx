/**
 * Book Desk beside Genie One (CAU-2219): one question answered by the app's own Ask and by Genie One, side by side in
 * the Ask panel, when the bank's comparison is on (CAU-2218). Each side shows its summary, its time and the app's two
 * checks on it (the number guard, the catalog check) and its rows, its SQL in a closed fold (Victor, 2026-10-21: the
 * business reader does not need the SQL first); Genie One's side runs
 * on after ours has answered (the panel polls it, `use-ask-panel.tsx`) and, when it fails, says why while our answer
 * stands alone. Under the pair, once Genie's side has ended and the comparison has a trace, the vote: which was better.
 */

import { Button, Skeleton } from "@databricks/appkit-ui/react";
import { CircleCheck, CircleHelp, ExternalLink, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { AnswerBody, answerFailed, Fold, RowsFold, SqlBlock } from "@/components/chat-answer";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import type { AskTurn } from "@/hooks/use-ask-panel";
import type { CatalogCheck, ComparedAnswer, ComparedSide, NumberGuard, VoteChoice } from "@/types/api-types";

export const VOTE_CHOICES: VoteChoice[] = ["Book Desk", "Genie", "Same"];

/** What Genie One's side says when it ended without an answer. */
const NO_ANSWER: Record<string, string> = {
  failed: "Genie failed",
  timeout: "Genie timed out",
  login_required: "Genie asks you to sign in again",
  unavailable: "Genie is not available here",
};

/**
 * Genie One's answer is markdown (headings, bold, citation links to its results and tables, a table of the result): as
 * plain lines here, the citations dropped (they point into the workspace; the conversation's link is under the rows)
 * and the tables left to the rows below.
 */
export function plainAnswer(markdown: string): string {
  return markdown
    .split("\n")
    .filter((line) => !/^\s*\|.*\|\s*$/.test(line))
    .join("\n")
    .replace(/\s*\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/[ \t]{2,}/g, " ")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/\*\*|__/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

/** Whole seconds from 1 s, one rule for both sides (round 1, design critic). */
function seconds(f: ReturnType<typeof useFmt>, s: number): string {
  return s < 1 ? "under 1 s" : `${f.int(Math.round(s))} s`;
}

/** A side's time: ", recorded" when it is the one measured live when the answer was recorded (the laptop's replay). */
function timeLabel(f: ReturnType<typeof useFmt>, side: ComparedSide): string {
  return `${seconds(f, side.seconds)}${side.recorded ? ", recorded" : ""}`;
}

/** Genie's answer split into its headline (its first paragraph, as bold as ours) and the rest. */
function headlineAndRest(summary: string): [string, string] {
  const [first = "", ...rest] = summary.split(/\n\s*\n/);
  return [first.trim(), rest.join("\n\n").trim()];
}

/** The pair, the line under it, and the vote. */
export function ComparedAnswerView({
  turn,
  answer,
  onVote,
  footer,
}: {
  turn: AskTurn;
  answer: ComparedAnswer;
  onVote: (choice: VoteChoice) => void;
  footer?: ReactNode;
}) {
  const { bank } = useBank();
  const f = useFmt();
  const c = answer.comparison;
  const genie = turn.genie ?? c.genie;
  const genieEnded = genie.status !== "running" || turn.genieError !== undefined;
  // our answer stands alone when Genie gave none: full width, Genie's note under it
  const genieAnswered = turn.genieError === undefined && (genie.status === "running" || genie.status === "answered");
  const recorded = c.bookDesk.recorded || (genieEnded && genie.recorded);
  return (
    <div className="space-y-4">
      <div className={`grid gap-4 ${genieAnswered ? "@xl/ask:grid-cols-2" : ""}`}>
        <BookDeskSide answer={answer} side={c.bookDesk} />
        <GenieSide side={genie} error={turn.genieError} />
      </div>
      <p className="text-xs text-muted-foreground">
        Data to {f.month(bank.window.to, "long")}, synthetic. Both answers are AI-generated; the checks are the app's own. Verify before acting on either.
        {recorded && " Replayed from a recording: a time marked recorded is the one measured live."}
      </p>
      {footer}
      {c.traceId !== null && genieEnded && <Vote turn={turn} onVote={onVote} />}
    </div>
  );
}

function SideFrame({ label, time, children }: { label: string; time: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={`${label}'s answer`} className="min-w-0 space-y-2 rounded-md border p-4">
      <header className="flex items-baseline justify-between gap-2">
        <h3 className="text-base font-semibold">{label}</h3>
        <span className="text-xs tabular-nums text-muted-foreground">{time}</span>
      </header>
      {children}
    </section>
  );
}

function BookDeskSide({ answer, side }: { answer: ComparedAnswer; side: ComparedSide }) {
  const f = useFmt();
  const failed = answerFailed(answer);
  const curated = answer.provider === "curated-local";
  return (
    <SideFrame label="Book Desk" time={curated ? "curated, no model" : timeLabel(f, side)}>
      <p className="text-sm font-semibold leading-snug">{failed ? "The query failed, so there is no answer" : side.summary}</p>
      <Checks guard={side.numberGuard} catalog={side.sql ? side.catalogCheck : null} />
      <AnswerBody answer={answer} failed={failed} narrow emptyHint="Ask it for a wider period." />
    </SideFrame>
  );
}

function GenieSide({ side, error }: { side: ComparedSide; error: string | undefined }) {
  const f = useFmt();
  if (error !== undefined) {
    return (
      <SideFrame label="Genie" time="">
        <p className="text-sm font-semibold leading-snug">No answer from Genie</p>
        <p className="text-sm text-muted-foreground">{error}</p>
      </SideFrame>
    );
  }
  if (side.status === "running") {
    return (
      <SideFrame label="Genie" time={`${seconds(f, side.seconds)} so far`}>
        <p className="text-sm text-muted-foreground">Genie is still answering.</p>
        <div className="space-y-2" aria-hidden>
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-4 w-3/5" />
        </div>
      </SideFrame>
    );
  }
  if (side.status !== "answered") {
    return (
      <SideFrame label="Genie" time={side.seconds > 0 ? timeLabel(f, side) : ""}>
        <p className="text-sm font-semibold leading-snug">{NO_ANSWER[side.status] ?? "No answer from Genie"}</p>
        {side.reason && <p className="text-sm text-muted-foreground">{side.reason}</p>}
        <p className="text-xs text-muted-foreground">The Book Desk's answer stands on its own.</p>
      </SideFrame>
    );
  }
  const [headline, rest] = headlineAndRest(plainAnswer(side.summary));
  return (
    <SideFrame label="Genie" time={timeLabel(f, side)}>
      <p className="text-sm font-semibold leading-snug">{headline || "Genie answered without a summary."}</p>
      {rest && <p className="whitespace-pre-line text-sm leading-snug">{rest}</p>}
      <Checks guard={side.numberGuard} catalog={side.sql && !side.answerSqlMissing ? side.catalogCheck : null} unchecked={side.answerSqlMissing || !side.sql} />
      {side.reason && <p className="text-xs text-muted-foreground">{side.reason}</p>}
      {side.rows.length > 0 ? <RowsFold rows={side.rows} /> : <p className="text-xs text-muted-foreground">Genie returned no rows.</p>}
      {side.sql && (
        <Fold label={side.answerSqlMissing ? "Show the check query Genie returned" : "Show the SQL Genie returned"}>
          <SqlBlock sql={side.sql} />
        </Fold>
      )}
      {side.deepLink && (
        <a href={side.deepLink} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs underline underline-offset-2">
          Open the conversation in Databricks
          <ExternalLink className="size-3" aria-hidden />
        </a>
      )}
    </SideFrame>
  );
}

/** The app's two checks on an answer: whether its figures are in its rows, and which catalogs its SQL reads. */
function Checks({ guard, catalog, unchecked = false }: { guard: NumberGuard | null; catalog: CatalogCheck | null; unchecked?: boolean }) {
  if (!guard && !catalog && !unchecked) return null;
  const fromPage = guard?.fromPage ?? [];
  return (
    <ul className="space-y-1 text-xs">
      {guard && (
        <Check ok={guard.passed}>
          {!guard.passed
            ? `Not in its rows, even rounded: ${guard.invented.join("; ")}`
            : fromPage.length
              ? "Every other figure is in its rows"
              : "Every figure is in its rows"}
        </Check>
      )}
      {fromPage.length > 0 && <Check ok={null}>{`From the page it was asked on, not its rows: ${fromPage.join("; ")}`}</Check>}
      {catalog && <Check ok={catalog.status === "inside" ? true : catalog.status === "outside" ? false : null}>{catalogLine(catalog)}</Check>}
      {unchecked && <Check ok={null}>Catalog not checked: Genie did not return the query behind its answer</Check>}
    </ul>
  );
}

function catalogLine(c: CatalogCheck): string {
  if (c.status === "inside") return `Reads only ${c.bankCatalog}`;
  if (c.status === "outside") return `Outside this bank's data: ${c.outside.join("; ")}`;
  return c.unresolved.length ? `Catalog not named for ${c.unresolved.join("; ")}` : "Its SQL names no table to check";
}

function Check({ ok, children }: { ok: boolean | null; children: ReactNode }) {
  const Icon = ok === true ? CircleCheck : ok === false ? TriangleAlert : CircleHelp;
  return (
    <li className={`flex items-start gap-1.5 ${ok === false ? "text-destructive" : "text-muted-foreground"}`}>
      <Icon className="mt-px size-3.5 shrink-0" aria-hidden />
      <span className="min-w-0 break-words">{children}</span>
    </li>
  );
}

function Vote({ turn, onVote }: { turn: AskTurn; onVote: (choice: VoteChoice) => void }) {
  const saved = turn.vote === "Same" ? "both the same" : turn.vote;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <fieldset aria-label="Which answer is better?" className="m-0 flex flex-wrap items-center gap-2 border-0 p-0">
        <legend className="float-left me-1 text-xs text-muted-foreground">Better:</legend>
        {VOTE_CHOICES.map((choice) => (
          <Button
            key={choice}
            type="button"
            size="sm"
            variant={turn.vote === choice ? "default" : "outline"}
            aria-pressed={turn.vote === choice}
            disabled={turn.voting !== undefined}
            onClick={() => onVote(choice)}
          >
            {choice}
          </Button>
        ))}
      </fieldset>
      {turn.voteError !== undefined ? (
        <p role="alert" className="text-xs text-destructive">
          The vote was not saved. Try again.
        </p>
      ) : (
        <p className="text-xs text-muted-foreground" aria-live="polite">
          {turn.voting ? "Saving your vote…" : saved ? `Saved: ${saved}. You can change it.` : ""}
        </p>
      )}
    </div>
  );
}
