/**
 * What Ask is doing while it answers in the panel (CAU-2224; Victor, 2026-10-21: "let's do A", the steps live): three
 * phases in the dashboard team's rail (`build-timeline.tsx`), the one under way on the bank's rail with its time so far,
 * then, as soon as they exist, the rows the query returned and the SQL with its reading in the closed fold the answer
 * uses (Victor, 2026-10-21: the SQL folded by default). No summary is shown here: it comes with the answer, once its
 * number guard has run, and the answer's view takes this one's place. The words hold with a model, with the curated
 * questions and in the replay alike: they name what happens to the question, not who does it.
 */

import { CircleCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Fold, RowsFold, SqlBlock } from "@/components/chat-answer";
import { useBank } from "@/hooks/use-bank";
import { type Fmt, useFmt } from "@/hooks/use-fmt";
import type { AskStepEvent } from "@/types/api-types";

type PhaseState = "done" | "current" | "waiting";

export interface Phase {
  key: "sql" | "query" | "summary";
  state: PhaseState;
  label: string;
  /** What the phase gave or is doing, in a few words. */
  detail: string;
}

const rowsLabel = (f: Fmt, n: number) => `${f.int(n)} ${n === 1 ? "row" : "rows"}`;
/** When a step was reached, in seconds since the question was sent. */
const at = (f: Fmt, s: number) => (s < 1 ? "at under 1 s" : `at ${f.int(Math.round(s))} s`);

const lastIndex = (steps: AskStepEvent[], step: AskStepEvent["step"]) => steps.map((s) => s.step).lastIndexOf(step);

/**
 * The latest SQL (a failed or refused query is written again) and the rows that SQL returned, if any yet; `retrying`
 * when the query is being written again, with `why`: after a run that failed (a `reading` with its reason after the SQL
 * step), or after the SQL guard refused it before it ran (a `reading` with its reason and no SQL step).
 */
export function latestOf(steps: AskStepEvent[]): {
  sql: AskStepEvent | null;
  rows: AskStepEvent | null;
  summarising: boolean;
  retrying: boolean;
  why: string | null;
} {
  const sqlAt = lastIndex(steps, "sql");
  const readingAt = lastIndex(steps, "reading");
  const why = readingAt > sqlAt ? (steps[readingAt]?.error ?? null) : null;
  const retrying = why !== null;
  const since = sqlAt >= 0 && !retrying ? steps.slice(sqlAt + 1) : [];
  const rows = since.find((s) => s.step === "rows") ?? null;
  return {
    sql: sqlAt >= 0 ? (steps[sqlAt] ?? null) : null,
    rows,
    summarising: rows !== null && since.some((s) => s.step === "summarising"),
    retrying,
    why,
  };
}

/** The three phases from the steps so far: the query, its run, the summary with its check. */
export function phasesOf(steps: AskStepEvent[], f: Fmt, bankName: string): Phase[] {
  const { sql, rows, summarising, retrying, why } = latestOf(steps);
  // a query that ran and failed has its SQL step; one the SQL guard refused never had one (it never ran)
  const reason = why && why.length > 160 ? `${why.slice(0, 159)}…` : why;
  const query: Phase = retrying
    ? { key: "sql", state: "current", label: sql ? "The query failed; writing it again" : "The query was refused; writing it again", detail: reason ?? "" }
    : sql
      ? { key: "sql", state: "done", label: "Query ready", detail: at(f, sql.seconds) }
      : { key: "sql", state: "current", label: "Turning the question into a query", detail: "" };
  const run: Phase = rows
    ? { key: "query", state: "done", label: "Ran the query", detail: `${rowsLabel(f, rows.rowCount ?? rows.rows?.length ?? 0)}, ${at(f, rows.seconds)}` }
    : sql && !retrying
      ? { key: "query", state: "current", label: `Running it on ${bankName}'s book`, detail: "" }
      : { key: "query", state: "waiting", label: "The query's rows", detail: "" };
  const summary: Phase = summarising
    ? { key: "summary", state: "current", label: "Writing the summary", detail: "Then checking every figure in it against the rows" }
    : { key: "summary", state: "waiting", label: "The summary", detail: "Shown once every figure in it is checked against the rows" };
  return [query, run, summary];
}

/** Seconds since the question was sent, ticking each second from the last step's time (the server's clock). */
function useSecondsSoFar(steps: AskStepEvent[]): number {
  const last = steps[steps.length - 1]?.seconds ?? 0;
  const [since, setSince] = useState(() => ({ base: last, at: Date.now(), now: Date.now() }));
  // a new step resets the base to the server's time, so the clock never runs ahead of what the server said
  if (since.base !== last) setSince({ base: last, at: Date.now(), now: Date.now() });
  useEffect(() => {
    const timer = setInterval(() => setSince((s) => ({ ...s, now: Date.now() })), 1000);
    return () => clearInterval(timer);
  }, []);
  return since.base + Math.max(0, since.now - since.at) / 1000;
}

export function AskSteps({ steps }: { steps: AskStepEvent[] }) {
  const f = useFmt();
  const { bank } = useBank();
  const phases = phasesOf(steps, f, bank.bankName);
  const { sql, rows, retrying } = latestOf(steps);
  const current = phases.find((p) => p.state === "current");
  const soFar = useSecondsSoFar(steps);
  const reading = sql?.note ? <p className="max-w-prose text-sm">How the question was read: {sql.note}</p> : null;
  return (
    <div className="space-y-4">
      <ol className="space-y-2" aria-label="What Ask is doing" aria-busy="true">
        {phases.map((p) => (
          <li
            key={p.key}
            aria-current={p.state === "current" ? "step" : undefined}
            className={`border-s-2 ps-2 ${p.state === "current" ? "border-[var(--primary)]" : "border-transparent"}`}
          >
            <span
              className={`flex items-center gap-1.5 text-sm ${p.state === "current" ? "font-semibold" : p.state === "waiting" ? "text-muted-foreground" : ""}`}
            >
              {p.state === "done" && <CircleCheck className="size-3.5 shrink-0 text-muted-foreground" aria-label="Done" />}
              {p.label}
            </span>
            {(p.detail || p.state === "current") && (
              <span className="block text-xs text-muted-foreground">
                {p.state === "current" ? [p.detail, `${f.int(Math.floor(soFar))} s so far`].filter(Boolean).join("; ") : p.detail}
              </span>
            )}
          </li>
        ))}
      </ol>
      {/* the phase under way, said once when it changes */}
      <p className="sr-only" role="status">
        {current ? `${current.label}.` : ""}
      </p>
      {rows && (
        <div className="space-y-2">
          <p className="text-xs text-muted-foreground">What the query returned. The summary follows once every figure in it is checked against these rows.</p>
          {(rows.rows ?? []).length > 0 ? <RowsFold rows={rows.rows ?? []} /> : <p className="text-sm text-muted-foreground">The query returned no rows.</p>}
        </div>
      )}
      {sql?.sql && (
        <Fold label={retrying ? "Show the SQL that failed" : rows ? "Show the SQL that ran" : "Show the SQL that is running"}>
          {reading}
          <SqlBlock sql={sql.sql} />
        </Fold>
      )}
    </div>
  );
}
