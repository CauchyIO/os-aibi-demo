/**
 * The dashboard team at work (CAU-2184): which agent is working, the round, every status line as it came,
 * and the time and cost against the build's budget, with Cancel; once the build has ended, the same lines
 * behind a disclosure. Beside the result: the review (passed, or passed with advice still open), how many
 * findings went back, and what each agent spent. Lines are the orchestrator's own plain words; nothing here
 * invents a figure.
 */

import { Badge, Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@databricks/appkit-ui/react";
import { Panel } from "@/components/panel";
import { type Fmt, useFmt } from "@/hooks/use-fmt";
import { duration, offset, TEAM } from "@/lib/build";
import type { AgentCostView, BuildCostView, BuildEventView, BuildView, ReviewView } from "@/types/dashboard-types";

/** "1 min 05 s so far, of a 6-minute budget; 72,399 of 700,000 input tokens". */
function spentLine(f: Fmt, cost: BuildCostView, seconds: number, budgetSeconds: number): string {
  const time = budgetSeconds > 0 ? `${duration(seconds)} so far, of a ${Math.round(budgetSeconds / 60)}-minute budget` : `${duration(seconds)} so far`;
  return `${time}; ${f.int(cost.inputTokens)} of ${f.int(cost.budgetInputTokens)} input tokens`;
}

function EventList({ events, startedAt }: { events: BuildEventView[]; startedAt: string }) {
  return (
    <ol className="space-y-2" aria-label="What the team did">
      {events.map((e) => {
        const rail = e.kind === "warning" ? "border-s-2 border-[var(--warning)] ps-2" : e.kind === "send_back" ? "border-s-2 border-[var(--primary)] ps-2" : "";
        return (
          <li key={e.seq} className="grid grid-cols-[3.25rem_minmax(0,1fr)] gap-x-3 text-sm sm:grid-cols-[3.25rem_9.5rem_minmax(0,1fr)]">
            <span className="num text-xs leading-5 text-muted-foreground">{offset(startedAt, e.at)}</span>
            <span className="hidden text-xs leading-5 text-muted-foreground sm:block">
              {e.agentTitle}
              {e.round > 1 ? `, round ${e.round}` : ""}
            </span>
            <span className={`min-w-0 ${rail} ${e.kind === "review" ? "font-medium" : ""}`}>
              <span className="block text-xs text-muted-foreground sm:hidden">
                {e.agentTitle}
                {e.round > 1 ? `, round ${e.round}` : ""}
              </span>
              {e.text}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** The four agents in their order: the working one on the bank's rail, the finished ones muted. */
function TeamSteps({ current }: { current: string | null }) {
  const at = TEAM.findIndex((t) => t.agent === current);
  return (
    <ol className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4" aria-label="The team">
      {TEAM.map((t, i) => {
        const now = t.agent === current;
        const done = at >= 0 && i < at;
        return (
          <li key={t.agent} aria-current={now ? "step" : undefined} className={`border-s-2 ps-2 ${now ? "border-[var(--primary)]" : "border-transparent"}`}>
            <span className={`block text-sm ${now ? "font-semibold" : done ? "text-muted-foreground" : ""}`}>{t.title}</span>
            <span className="block text-xs text-muted-foreground">{now ? "Working now" : done ? "Done this round" : t.job}</span>
          </li>
        );
      })}
    </ol>
  );
}

/** A running build: who works, the round, the lines so far, time and cost against the budget, and Cancel. */
export function BuildTimeline({ build, onCancel, cancelling }: { build: BuildView; onCancel: () => void; cancelling: boolean }) {
  const f = useFmt();
  const who = build.agentTitle ?? "The team";
  // a small question goes to Ask once the interpreter has read it (CAU-2210): no team, no rounds
  const asking = build.agent === "ask";
  return (
    <section aria-label="The build in progress" aria-live="polite">
      <Panel
        message={asking ? "Answering in the chat" : `Round ${build.round}: ${who === "Builder" ? "the builder" : who} is working`}
        subject={asking ? "A short answer: one query through Ask, no dashboard built" : "Building your dashboard; you can leave this page and come back"}
        actions={
          <Button variant="outline" onClick={onCancel} disabled={cancelling}>
            {cancelling ? "Cancelling…" : asking ? "Cancel" : "Cancel the build"}
          </Button>
        }
      >
        <div className="space-y-6">
          {!asking && <TeamSteps current={build.agent} />}
          {/* the team's budget means nothing for one Ask query: only the time it has taken */}
          <p className="text-xs text-muted-foreground">
            {asking ? `${duration(build.seconds)} so far` : spentLine(f, build.cost, build.seconds, build.budgetSeconds)}
          </p>
          <EventList events={build.events} startedAt={build.startedAt} />
        </div>
      </Panel>
    </section>
  );
}

/** A finished build's lines, folded away under one line that says how it went. */
export function BuildHistory({ build }: { build: BuildView }) {
  const rounds = Math.max(1, ...build.events.map((e) => e.round));
  return (
    <details className="space-y-2">
      <summary className="cursor-pointer text-sm">
        What the team did, line by line: {rounds} {rounds === 1 ? "round" : "rounds"} in {duration(build.seconds)}
      </summary>
      <div className="pt-2">
        <EventList events={build.events} startedAt={build.startedAt} />
      </div>
    </details>
  );
}

function verdictText(review: ReviewView): string {
  return review.verdict === "passed" ? "Review passed" : "Review passed, with advice";
}

/** The review beside the result: verdict, what it found still open, and the cost per agent against the budget. */
export function ReviewSummary({ review, rounds, agents, cost }: { review: ReviewView; rounds: number; agents: AgentCostView[]; cost: BuildCostView }) {
  const f = useFmt();
  return (
    <Panel
      message={verdictText(review)}
      subject={`${rounds} ${rounds === 1 ? "round" : "rounds"}; ${review.sendBacks} ${review.sendBacks === 1 ? "point" : "points"} sent back, each to the agent that owns it`}
    >
      <div className="space-y-6">
        <p className="max-w-prose text-sm">{review.summary}</p>
        {review.openFindings.length > 0 && (
          <div className="space-y-2">
            <h3 className="text-xs text-muted-foreground">Still open</h3>
            <ul className="space-y-2">
              {review.openFindings.map((o) => (
                <li key={`${o.owner}:${o.text}`} className="flex max-w-prose items-start gap-2 text-sm">
                  <Badge variant="outline" className="shrink-0 font-normal">
                    {o.severity === "advisory" ? "Advice" : "Blocking"}
                  </Badge>
                  <span>
                    <span className="text-muted-foreground">{o.ownerTitle}: </span>
                    {o.text}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {agents.length > 0 && (
          <details className="space-y-2">
            <summary className="cursor-pointer text-sm">
              What each agent spent: {f.int(cost.toolCalls)} tool calls, {f.int(cost.inputTokens)} input tokens, {duration(cost.seconds)}
            </summary>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Agent</TableHead>
                  <TableHead className="text-end">Runs</TableHead>
                  <TableHead className="hidden text-end sm:table-cell">Tool calls</TableHead>
                  <TableHead className="text-end">Input tokens</TableHead>
                  <TableHead className="hidden text-end sm:table-cell">Output tokens</TableHead>
                  <TableHead className="text-end">Time</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {agents.map((a) => (
                  <TableRow key={a.agent}>
                    <TableCell>{a.title}</TableCell>
                    <TableCell className="num text-end">{f.int(a.runs)}</TableCell>
                    <TableCell className="num hidden text-end sm:table-cell">{f.int(a.toolCalls)}</TableCell>
                    <TableCell className="num text-end">{f.int(a.inputTokens)}</TableCell>
                    <TableCell className="num hidden text-end sm:table-cell">{f.int(a.outputTokens)}</TableCell>
                    <TableCell className="num text-end">{duration(a.seconds)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <p className="text-xs text-muted-foreground">
              In all: {f.int(cost.toolCalls)} of {f.int(cost.budgetToolCalls)} tool calls, {f.int(cost.inputTokens)} of {f.int(cost.budgetInputTokens)} input
              tokens, {f.int(cost.outputTokens)} of {f.int(cost.budgetOutputTokens)} output tokens, {duration(cost.seconds)}.
            </p>
          </details>
        )}
      </div>
    </Panel>
  );
}
