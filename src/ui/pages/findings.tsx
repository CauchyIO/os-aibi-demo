import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Select, SelectContent, SelectItem, SelectTrigger, SelectValue, Tabs, TabsList, TabsTrigger } from "@databricks/appkit-ui/react";
import { Page } from "@/components/page";
import { Panel } from "@/components/panel";
import { Kpi, KpiRow } from "@/components/kpi";
import { RowsList, RowsTable } from "@/components/rows-table";
import { SeverityBadge } from "@/components/severity";
import { EmptyState, ErrorState, Loading } from "@/components/states";
import { getJson, postJson } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { type Fmt, useFmt } from "@/hooks/use-fmt";
import { inboxLine, liveAt, threadNote, threads, type FindingThread } from "@/lib/findings";
import { label, moneyScale } from "@/lib/format";
import type { AgentInfo, AgentRunResult, Finding, Row } from "@/types/api-types";

// The banks a mover paid (`moved_to`, CAU-2187) are listed largest first in the cell; the header stays short so the
// table fits (CAU-2189), and the order is not said on screen (an advisory left open, OA-139); the
// count beside them (`banks_moved_to`) stays in the data for sorting and filtering, and off this
// table, where it repeats the names in the cell. Names keep their casing through the table's own labelling.
const ROW_HEADERS: Record<string, string> = { moved_to: "Moved to" };
// the yes/no flags behind the evidence's shares stay in the data and off the table, which they would push past the panel
const HIDDEN_COLUMNS = new Set(["banks_moved_to", "owner_kind", "has_mortgage", "has_transactional_account"]);
// who first and identifiers last, whatever order an agent's rows carry (CAU-2189)
const LEAD_COLUMNS = ["name", "last_name", "first_name", "borrower"];
// context a medium-width table leaves out; the name, the money, the banks, the partner and the id stay
const CONTEXT_COLUMNS = new Set(["segment", "region_name", "distinct_products"]);
const TRAIL_COLUMNS = ["customer_id", "loan_id", "case_id"];

/** A finding's rows with the last and first name in one cell ("Hughes, John"), one column narrower. */
function displayRows(rows: Row[]): Row[] {
  if (!rows.some((r) => "last_name" in r && "first_name" in r)) return rows;
  return rows.map(({ last_name, first_name, ...rest }) => ({ name: [last_name, first_name].filter((x) => x != null && x !== "").join(", "), ...rest }));
}

/** A finding's columns: names first, identifiers last, the rest in the agent's order. */
function findingColumns(rows: Row[]): string[] {
  const keys = Object.keys(rows[0] ?? {}).filter((c) => !HIDDEN_COLUMNS.has(c));
  const lead = LEAD_COLUMNS.filter((c) => keys.includes(c));
  const trail = TRAIL_COLUMNS.filter((c) => keys.includes(c));
  return [...lead, ...keys.filter((c) => !lead.includes(c) && !trail.includes(c)), ...trail];
}
// the columns of a finding's rows that hold money, shown in the bank's currency with one unit per column
const MONEY_COLUMNS = new Set([
  "kept_balance",
  "moved_out",
  "outstanding",
  "balloon",
  "amount",
  "loss_amount",
  "income_at_maturity",
  "annual_payment_after_conversion",
  "net_flow",
]);

/** The formats of a finding's rows table: money with its currency, a missing relationship owner said in words. */
function rowFormats(rows: Row[], f: Fmt): Record<string, (value: unknown) => string> {
  const out: Record<string, (value: unknown) => string> = {};
  for (const c of Object.keys(rows[0] ?? {})) {
    if (MONEY_COLUMNS.has(c)) {
      const mode = moneyScale(rows.map((r) => r[c]));
      out[c] = (v) => (v == null ? "" : f.money(v, mode));
    }
  }
  if ("relationship_owner" in (rows[0] ?? {})) out["relationship_owner"] = (v) => (v == null ? "None on record" : String(v));
  return out;
}

/** A cron expression in words, for the schedule column. */
function scheduleWords(cron: string): string {
  const [min = "0", hour = "*", dom = "*", , dow = "*"] = cron.split(/\s+/);
  const time = hour.startsWith("*/") ? `every ${hour.slice(2)} hours` : `${hour.padStart(2, "0")}:${min.padStart(2, "0")}`;
  const days = ["Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays"];
  if (dow !== "*") return `${days[Number(dow)] ?? dow} ${time}`;
  if (dom !== "*") return `Day ${dom} of the month, ${time}`;
  return hour.startsWith("*/") ? time.charAt(0).toUpperCase() + time.slice(1) : `Daily ${time}`;
}

const MONTHS = Array.from({ length: 24 }, (_, i) => {
  const idx = 2024 * 12 + 9 + i;
  return `${Math.floor(idx / 12)}-${String((idx % 12) + 1).padStart(2, "0")}`;
}).reverse();

export interface FindingsProps {
  /** The months the bank's story happened in, offered when nothing is open ("January or June 2026"). */
  storyMonths: string;
}

export function FindingsPage({ storyMonths }: FindingsProps) {
  const { bank, key } = useBank();
  const f = useFmt();
  const qc = useQueryClient();
  const [asOf, setAsOf] = useState<string>("latest");
  const [open, setOpen] = useState<string | null>(null);
  const [view, setView] = useState<"open" | "resolved">("open");
  const findings = useQuery({ queryKey: ["findings", key], queryFn: () => getJson<Finding[]>("/api/agents/findings", key) });
  const agents = useQuery({ queryKey: ["agents"], queryFn: () => getJson<AgentInfo[]>("/api/agents", key) });
  const run = useMutation({
    mutationFn: () => postJson<AgentRunResult[]>("/api/agents/run", asOf === "latest" ? {} : { asOf }, key),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["findings", key] }),
  });
  const setStatus = useMutation({
    mutationFn: ({ ids, status }: { ids: string[]; status: Finding["status"] }) =>
      Promise.all(
        ids.map((id) =>
          fetch(`/api/agents/findings/${id}`, {
            method: "PATCH",
            headers: { "content-type": "application/json", "x-bank-profile": key },
            body: JSON.stringify({ status }),
          }),
        ),
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["findings", key] }),
  });
  const list = findings.data ?? [];
  const all = threads(list, ["new"], bank.window.to);
  // a thread its agent resolved leaves the open inbox for the Resolved view (CAU-2195)
  const openThreads = all.filter((t) => t.resolution === null);
  const resolvedThreads = all.filter((t) => t.resolution !== null);
  // a count only once the findings are in: "…" while loading, "n/a" when they could not be read, never a false 0
  const counted = (value: number) => (findings.data ? f.int(value) : findings.error ? "n/a" : "…");
  const firstResolved = resolvedThreads.map((t) => t.resolution?.sinceMonth ?? "").sort()[0];
  const shown = view === "open" ? openThreads : resolvedThreads;
  const closed = threads(list, ["acknowledged", "dismissed"]);
  const lastRun = run.data;
  const newFromRun = lastRun?.reduce((s, r) => s + r.findings.length, 0) ?? 0;
  const resolvedByRun = lastRun?.reduce((s, r) => s + (r.resolved?.length ?? 0), 0) ?? 0;
  const myAgents = agents.data?.filter((a) => a.profiles.includes(key)) ?? [];

  const decide = (t: FindingThread, status: Finding["status"]) => setStatus.mutate({ ids: [t.latest, ...t.earlier].map((x) => x.findingId), status });

  return (
    <Page
      question="What changed, why, and what should we do about it?"
      lead="Each agent reads the saved queries on its schedule and writes a finding when something moved: the numbers, an explanation, a priced proposal and a report."
      aside={
        <div className="flex flex-wrap items-center gap-2">
          <Select value={asOf} onValueChange={setAsOf}>
            <SelectTrigger className="w-56" aria-label="Month to run the agents as of">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="latest">As of the latest month</SelectItem>
              {MONTHS.map((m) => (
                <SelectItem key={m} value={m}>
                  As of {f.month(m)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button onClick={() => run.mutate()} disabled={run.isPending}>
            {run.isPending ? "Running…" : "Run agents now"}
          </Button>
        </div>
      }
    >
      <Panel
        message={findings.data ? inboxLine(all, f.int) : "Findings inbox"}
        subject={`${bank.bankName} findings inbox at ${f.month(bank.window.to)}; one line per subject, earlier months behind it`}
      >
        <KpiRow columns={4}>
          <Kpi label="Act now" value={counted(liveAt(openThreads, "act"))} period={`Raised at ${f.month(bank.window.to)}`} tone="bad" />
          <Kpi label="Watch" value={counted(liveAt(openThreads, "watch"))} period={`Raised at ${f.month(bank.window.to)}`} tone="watch" />
          <Kpi
            label="Resolved"
            value={counted(resolvedThreads.length)}
            period={firstResolved ? `Since ${f.month(firstResolved)}, by the agent that raised them` : "Cleared by the agent that raised them"}
          />
          {lastRun ? (
            <Kpi
              label="New from the last run"
              value={f.int(newFromRun)}
              period={`${resolvedByRun ? `${f.int(resolvedByRun)} resolved; ` : ""}${f.int(lastRun.reduce((s, r) => s + r.elapsedMs, 0))} ms, this session`}
            />
          ) : (
            <Kpi label="Agents on this bank" value={agents.data ? f.int(myAgents.length) : "…"} period="Each on its own schedule" />
          )}
        </KpiRow>
        {lastRun?.some((r) => r.error) && (
          <p className="mt-3 text-sm text-[var(--destructive)]" role="alert">
            {lastRun
              .filter((r) => r.error)
              .map((r) => `${r.agentKey}: ${r.error}`)
              .join("; ")}
          </p>
        )}
      </Panel>

      <Panel
        message="Findings"
        subject={
          view === "open"
            ? "Open a line for the evidence, the proposal and the report"
            : "Closed by the agent that raised them once the condition cleared; open a line for the figures"
        }
        actions={
          <Tabs value={view} onValueChange={(v) => setView(v === "resolved" ? "resolved" : "open")}>
            <TabsList aria-label="Which findings to show">
              <TabsTrigger value="open">Open {findings.data ? f.int(openThreads.length) : ""}</TabsTrigger>
              <TabsTrigger value="resolved">Resolved {findings.data ? f.int(resolvedThreads.length) : ""}</TabsTrigger>
            </TabsList>
          </Tabs>
        }
      >
        {findings.isPending ? (
          <Loading />
        ) : findings.error ? (
          <ErrorState message={(findings.error as Error).message} action={{ label: "Try again", onClick: () => void findings.refetch() }} />
        ) : shown.length === 0 ? (
          <EmptyState
            title={view === "resolved" ? "Nothing resolved yet" : "Nothing open"}
            hint={
              view === "resolved"
                ? "An agent resolves a finding when a later run no longer finds the condition that raised it."
                : resolvedThreads.length
                  ? "Every finding raised so far has been resolved by its agent."
                  : `Pick a month the story happened in, for example ${storyMonths}, and run the agents.`
            }
          />
        ) : (
          <ul className="divide-y">
            {shown.map((t) => {
              const fnd = t.latest;
              const isOpen = open === fnd.findingId;
              const res = t.resolution;
              // the rows as shown, computed once: the name in one cell, names first and identifiers last
              const shownRows = displayRows(fnd.rows);
              const shownColumns = findingColumns(shownRows);
              return (
                <li key={fnd.findingId} className="space-y-3 py-3">
                  <button
                    type="button"
                    className="flex w-full items-start gap-3 text-left"
                    onClick={() => setOpen(isOpen ? null : fnd.findingId)}
                    aria-expanded={isOpen}
                  >
                    {/* a fixed badge column, so the opened details line up with the headline whatever the badge says */}
                    <span className="flex min-w-20 shrink-0 sm:w-32">
                      <SeverityBadge severity={t.severity} stale={t.stale} resolved={res !== null} raised={f.month(fnd.asOfMonth)} />
                    </span>
                    <span className="min-w-0 flex-1 space-y-1">
                      <span className="block text-sm font-medium leading-snug">{res ? res.sentence : fnd.title}</span>
                      <span className={`block text-xs text-muted-foreground ${res ? "line-clamp-2" : ""}`}>
                        {threadNote(t, f.month)}
                        {res && `: ${fnd.title}`}
                        {t.earlier.length > 0 && `; also raised ${t.earlier.map((e) => f.month(e.asOfMonth)).join(", ")}`}
                        {fnd.authoredBy !== "rules" && "; worded by the model from the agent's figures"}
                      </span>
                    </span>
                  </button>
                  {isOpen && (
                    <div className="space-y-6 pl-0 sm:pl-[8.75rem]">
                      {res && (
                        <div className="space-y-2">
                          <h3 className="text-xs text-muted-foreground">
                            {res.sinceMonth === res.asOfMonth
                              ? `Resolved ${f.month(res.asOfMonth)}`
                              : `Resolved ${f.month(res.sinceMonth)}; still clear at ${f.month(res.asOfMonth)}`}
                          </h3>
                          <KpiRow>
                            {[res.figure, ...res.evidence].map((e) => (
                              <Kpi key={e.label} label={e.label} value={e.value} />
                            ))}
                          </KpiRow>
                        </div>
                      )}
                      <div className="space-y-2">
                        {res && (
                          <h3 className="text-xs text-muted-foreground">
                            What the {fnd.agentName.toLowerCase()} raised in {f.month(fnd.asOfMonth)}
                          </h3>
                        )}
                        <p className="max-w-prose text-sm">{fnd.explanation}</p>
                      </div>
                      <KpiRow>
                        {fnd.evidence.map((e) => (
                          <Kpi key={e.label} label={e.label} value={e.value} />
                        ))}
                      </KpiRow>
                      {/* the accent means something is to be done; a resolved finding's proposal is history */}
                      <div className={res ? "space-y-1" : "accent-rail space-y-1 pl-3"}>
                        <p className="text-xs text-muted-foreground">{res ? `What it proposed in ${f.month(fnd.asOfMonth)}` : "Proposed change"}</p>
                        <p className="max-w-prose text-sm">{fnd.proposal}</p>
                      </div>
                      {fnd.rows.length > 0 &&
                        (() => {
                          // the rows take the panel's full width (out of the indent) and switch to a table only when the
                          // panel itself is wide enough for one, whatever the viewport (a container query, CAU-2189)
                          const rowsView = (
                            <>
                              <div className="hidden @5xl:block">
                                <RowsTable
                                  rows={shownRows}
                                  columns={shownColumns}
                                  format={rowFormats(fnd.rows, f)}
                                  headers={{ ...ROW_HEADERS, kept_balance: `Kept at ${f.month(fnd.asOfMonth)}` }}
                                  limit={15}
                                />
                              </div>
                              {/* a medium panel (a 1280 laptop) keeps the table without the context columns */}
                              <div className="hidden @3xl:block @5xl:hidden">
                                <RowsTable
                                  rows={shownRows}
                                  columns={shownColumns.filter((c) => !CONTEXT_COLUMNS.has(c))}
                                  format={rowFormats(fnd.rows, f)}
                                  headers={{ ...ROW_HEADERS, kept_balance: `Kept at ${f.month(fnd.asOfMonth)}` }}
                                  limit={15}
                                />
                              </div>
                              {/* a narrower panel (a tablet, a phone) turns the rows into a list, as a dashboard's table does */}
                              <div className="space-y-1 @3xl:hidden">
                                <RowsList
                                  rows={shownRows}
                                  columns={shownColumns}
                                  formats={rowFormats(fnd.rows, f)}
                                  headers={{ ...ROW_HEADERS, kept_balance: `Kept at ${f.month(fnd.asOfMonth)}` }}
                                  limit={10}
                                />
                                {fnd.rows.length > 10 && (
                                  <p className="text-xs text-muted-foreground">
                                    The first {f.int(10)} of {f.int(fnd.rows.length)} rows.
                                  </p>
                                )}
                              </div>
                            </>
                          );
                          // a resolved finding's list is history: behind a disclosure, so the resolution stays the summary
                          return res ? (
                            <details className="@container space-y-1 sm:-ml-14">
                              <summary className="cursor-pointer text-xs text-muted-foreground">
                                Who and what, as raised in {f.month(fnd.asOfMonth)} ({f.int(fnd.rows.length)} rows)
                              </summary>
                              {rowsView}
                            </details>
                          ) : (
                            <div className="@container space-y-1 sm:-ml-14">
                              <p className="text-xs text-muted-foreground">Who and what</p>
                              {rowsView}
                            </div>
                          );
                        })()}
                      {t.earlier.length > 0 && (
                        <div className="space-y-1">
                          <p className="text-xs text-muted-foreground">Earlier runs</p>
                          <ul className="space-y-1 text-sm">
                            {t.earlier.map((e) => (
                              <li key={e.findingId}>
                                <span className="text-muted-foreground">As of {f.month(e.asOfMonth)}:</span> {e.title}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      <div className="flex flex-wrap items-center gap-2 text-sm">
                        {fnd.reportPath && (
                          <a className="underline underline-offset-4" href={fnd.reportPath} target="_blank" rel="noreferrer">
                            Open the report
                          </a>
                        )}
                        <span className="basis-full text-xs text-muted-foreground sm:basis-auto" title={fnd.queryKeys.join(", ")}>
                          Queries: {fnd.queryKeys.map((q) => label(q)).join(", ")}
                        </span>
                        {/* the decision pair stays together and on the right, however the line wraps; a resolved
                            finding waits for no decision */}
                        {!res && (
                          <div className="ml-auto flex shrink-0 gap-2">
                            <Button variant="outline" size="sm" disabled={setStatus.isPending} onClick={() => decide(t, "acknowledged")}>
                              Acknowledge
                            </Button>
                            <Button variant="ghost" size="sm" disabled={setStatus.isPending} onClick={() => decide(t, "dismissed")}>
                              Dismiss
                            </Button>
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Panel>

      {closed.length > 0 && (
        <Panel message={`${f.int(closed.length)} decided`} subject="Acknowledged or dismissed">
          <ul className="divide-y">
            {closed.map((t) => (
              <li key={t.latest.findingId} className="flex items-start gap-3 py-2 text-sm text-muted-foreground">
                <SeverityBadge severity={t.severity} resolved={t.resolution !== null} />
                <span className="min-w-0 flex-1">
                  {t.latest.title}{" "}
                  <span className="text-xs">
                    ({t.latest.status}, as of {f.month(t.latest.asOfMonth)})
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      )}

      <Panel message="The agents and their schedules" subject="Each agent reads its saved queries on its own schedule">
        {agents.isPending ? (
          <Loading />
        ) : agents.error ? (
          <ErrorState message={(agents.error as Error).message} action={{ label: "Try again", onClick: () => void agents.refetch() }} />
        ) : (
          <>
            <div className="hidden @5xl/page:block">
              <RowsTable
                rows={myAgents.map((a) => ({
                  name: a.name,
                  purpose: a.purpose,
                  schedule: scheduleWords(a.schedule),
                  queries: a.queryKeys.map((q) => label(q)).join(", "),
                }))}
                wrap={["purpose", "queries"]}
                headers={{ queries: "Reads" }}
              />
            </div>
            <ul className="divide-y @5xl/page:hidden">
              {myAgents.map((a) => (
                <li key={a.key} className="space-y-1 py-3">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-sm font-medium">{a.name}</span>
                    <span className="shrink-0 text-xs text-muted-foreground">{scheduleWords(a.schedule)}</span>
                  </div>
                  <p className="text-sm text-muted-foreground">{a.purpose}</p>
                </li>
              ))}
            </ul>
          </>
        )}
      </Panel>
    </Page>
  );
}
