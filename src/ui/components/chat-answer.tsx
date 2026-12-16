/**
 * A small question answered in the chat (CAU-2210): the dashboard team's interpreter judged that one figure, one
 * short list or one short table answers it, so Ask answered it in the conversation instead of the team building a
 * dashboard. The reply shows what Ask shows: the summary under the number guard, the AI note, who the query ran as,
 * how the question was read, the SQL that ran and the rows; and "Make this a dashboard", which builds one for the
 * same question.
 */

import { Badge, Button, Collapsible, CollapsibleContent, CollapsibleTrigger } from "@databricks/appkit-ui/react";
import { ChevronRight } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Panel } from "@/components/panel";
import { RowsList, RowsTable } from "@/components/rows-table";
import { EmptyState, ErrorState } from "@/components/states";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import type { GenieAnswer, Row, WhoAmI } from "@/types/api-types";
import type { ChatAnswerView } from "@/types/dashboard-types";

/** Rows a phone lists, as the table shows, before it says how many there were. */
const PHONE_ROWS = 30;

/** Who the query ran as, never the viewer's address: on Databricks their own permissions or the app's; locally the developer's copy. */
export function identityLine(who: WhoAmI | undefined): string | null {
  if (!who) return null;
  if (who.source === "databricks") {
    return who.executionIdentity.startsWith("on behalf of") ? "Answers use your Databricks permissions" : "Answers use the app's Databricks permissions";
  }
  return "Answers use the local developer's read-only copy of the book";
}

/** Ask's line for a query that ran and returned nothing (`NO_ROWS` in `src/bookdesk/genie/model_genie.py`). */
const NO_ROWS = "The query returned no rows.";

/**
 * An answer straight from Ask whose query ran and left nothing to show: it failed, or the model's corrected query
 * could not be read. The server's rule for the team's answers (`_answer_failed` in `src/bookdesk/routes/dashboards.py`),
 * for the answers that come from `/api/genie/ask`, which carry no such flag. A curated answer's saved SQL ran as written:
 * no rows there is an empty result, never a failure.
 */
export function answerFailed(a: GenieAnswer): boolean {
  return a.provider !== "curated-local" && a.sql !== "" && a.rows.length === 0 && a.summary !== NO_ROWS;
}

export function aiNote(a: GenieAnswer, failed: boolean): string {
  if (a.provider === "curated-local") {
    return `Answered from the curated question list${a.matchedQuestion ? ` as "${a.matchedQuestion}"` : ""}; the SQL below is what ran.`;
  }
  if (failed) return "AI-generated: the model wrote the SQL below, and it did not run to an answer.";
  // the laptop's Ask replay (CAU-2215, `ASK_REPLAY`): the model's words are a recording, the rows are run now
  if (a.model?.endsWith(", replayed")) {
    return "AI-generated, replayed from a recording: the model wrote the SQL and the summary when it was recorded; the rows are what the query returns now. Verify before acting on it.";
  }
  return "AI-generated: the model wrote the SQL and the summary; the rows are what the query returned. Verify before acting on it.";
}

/** An answer's rows as a list, at most `PHONE_ROWS` of them, saying when there were more (a narrow column, any screen). */
export function AnswerRows({ rows }: { rows: Row[] }) {
  const f = useFmt();
  const columns = Object.keys(rows[0] ?? {});
  // the list heads each row with its first column when that names the row (an origin, a month); a figure first
  // (a count) keeps its label like the others
  const listColumns = typeof rows[0]?.[columns[0] ?? ""] === "number" ? ["", ...columns] : columns;
  return (
    <>
      <RowsList rows={rows} columns={listColumns} formats={{}} limit={PHONE_ROWS} />
      {rows.length > PHONE_ROWS && (
        <p className="text-xs text-muted-foreground">
          The first {f.int(PHONE_ROWS)} of {f.int(rows.length)} rows.
        </p>
      )}
    </>
  );
}

/**
 * An answer's rows behind a closed fold in the Ask panel (Victor, 2026-10-22: "this very long month details doesnt add
 * anything ... can we hide those details and make it also foldable?", CAU-2248): the summary and its checks say what
 * matters; the rows stay one click away as the evidence the number guard checked.
 */
export function RowsFold({ rows }: { rows: Row[] }) {
  const f = useFmt();
  return (
    <Fold label={rows.length === 1 ? "Show the row" : `Show the ${f.int(rows.length)} rows`}>
      <AnswerRows rows={rows} />
    </Fold>
  );
}

/**
 * A closed fold for what a business reader does not need first (Victor, 2026-10-21: "they dont need such detailed and
 * huge SQL queries. Make it foldable and fold by default"): the AppKit `Collapsible`, its trigger a button the keyboard
 * reaches, its content mounted only once opened.
 */
export function Fold({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <Collapsible open={open} onOpenChange={setOpen} className="min-w-0">
      <CollapsibleTrigger className="inline-flex items-center gap-1 rounded-sm text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-ring">
        <ChevronRight className={`size-3.5 shrink-0 transition-transform motion-reduce:transition-none ${open ? "rotate-90" : ""}`} aria-hidden />
        {label}
      </CollapsibleTrigger>
      <CollapsibleContent className="min-w-0 space-y-3 pt-2">{children}</CollapsibleContent>
    </Collapsible>
  );
}

/** The SQL of an answer as it is shown inside its fold. */
export function SqlBlock({ sql }: { sql: string }) {
  // wraps at spaces, never inside an identifier; a long one scrolls inside the block (round 1, design critic)
  return <pre className="overflow-x-auto whitespace-pre-wrap rounded bg-muted p-3 text-xs">{sql}</pre>;
}

/**
 * What an answer shows under its summary, wherever it is shown: who the query ran as (when given), the AI note, a
 * footnote of the caller's and the rows; how the question was read and the SQL that ran sit in a closed fold, "Show the
 * SQL that ran" (CAU-2219, Victor's change of 2026-10-21). `narrow` lists the rows at every width, for a column as narrow
 * as a phone on any screen (the docked Ask panel, CAU-2213).
 */
export function AnswerBody({
  answer: a,
  failed,
  identity = null,
  footnote,
  narrow = false,
  emptyHint = "Ask it for a wider period, or make it a dashboard.",
}: {
  answer: GenieAnswer;
  failed: boolean;
  identity?: string | null;
  footnote?: ReactNode;
  narrow?: boolean;
  /** What to try when the query returned no rows: the caller knows what it offers. */
  emptyHint?: string;
}) {
  const list = <AnswerRows rows={a.rows} />;
  const reading = a.note && a.note !== a.summary ? <p className="max-w-prose text-sm">How the question was read: {a.note}</p> : null;
  return (
    <div className="min-w-0 space-y-4">
      <div className="space-y-2">
        {identity && (
          <Badge variant="outline" className="max-w-full whitespace-normal rounded-md text-start font-normal">
            {identity}
          </Badge>
        )}
        <p className="max-w-prose text-xs text-muted-foreground">{aiNote(a, failed)}</p>
      </div>
      {footnote}
      {a.rows.length > 0 ? (
        narrow ? (
          <RowsFold rows={a.rows} />
        ) : (
          // a table on a wide page, a list on a narrow one (the page column's width, which the docked Ask panel narrows),
          // so no column hides behind a sideways scroll
          <>
            <div className="hidden @5xl/page:block">
              <RowsTable rows={a.rows} limit={30} />
            </div>
            <div className="space-y-2 @5xl/page:hidden">{list}</div>
          </>
        )
      ) : failed ? (
        <ErrorState message={a.summary} />
      ) : a.sql ? (
        <EmptyState title="The query returned no rows" hint={emptyHint} />
      ) : null}
      {a.sql ? (
        <Fold label={failed ? "Show the SQL that failed" : "Show the SQL that ran"}>
          {reading}
          <SqlBlock sql={a.sql} />
        </Fold>
      ) : (
        <>
          <p className="text-xs text-muted-foreground">No query ran: the question could not be turned into one.</p>
          {reading && <Fold label="Show how the question was read">{reading}</Fold>}
        </>
      )}
    </div>
  );
}

export function ChatAnswerPanel({
  view,
  who,
  onMakeDashboard,
  busy,
}: {
  view: ChatAnswerView;
  who: WhoAmI | undefined;
  onMakeDashboard: () => void;
  busy: boolean;
}) {
  const { bank } = useBank();
  const f = useFmt();
  const a = view.answer;
  const failed = view.failed;
  const seconds = Math.max(1, Math.round(view.seconds));
  return (
    <section aria-label="The answer in the chat">
      <Panel
        message={failed ? "The query failed, so there is no answer" : a.summary}
        subject={`${a.question}; data to ${f.month(bank.window.to, "long")}`}
        actions={
          <Button variant="outline" onClick={onMakeDashboard} disabled={busy}>
            Make this a dashboard
          </Button>
        }
      >
        <AnswerBody
          answer={a}
          failed={failed}
          identity={identityLine(who)}
          footnote={
            <p className="max-w-prose text-xs text-muted-foreground">
              {failed
                ? "Sent to Ask, not built as a dashboard"
                : `Answered in the chat in ${f.int(seconds)} ${seconds === 1 ? "second" : "seconds"}, not as a dashboard`}
              : {view.reason}
            </p>
          }
        />
      </Panel>
    </section>
  );
}
