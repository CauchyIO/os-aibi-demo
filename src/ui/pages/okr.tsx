/**
 * Objectives and key results. One view per domain: the objective, a panel per key result with its
 * position against the baseline and the targets, the status the configured rule gives, the
 * twelve-month series, and under each panel the rule and the collapsible "How this is measured"
 * text that the interpretation agent reads. Every figure comes from /api/okr, which applies the
 * formula in src/apps/<bank>/okr.yaml to the saved query named in the panel's footer.
 */

import { Link, useParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { Badge, Progress } from "@databricks/appkit-ui/react";
import { Page } from "@/components/page";
import { Panel } from "@/components/panel";
import { Kpi, KpiRow } from "@/components/kpi";
import { ErrorState, Loading } from "@/components/states";
import { MonthLine } from "@/components/charts";
import { getJson } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt, type Fmt } from "@/hooks/use-fmt";
import { label } from "@/lib/format";
import { STATUS_TEXT, formatUnit, headline, judgedAgainst } from "@/lib/okr";
import type { OkrDomainResult, OkrDomainSummary, OkrFilter, OkrKeyResultResult, OkrSide, OkrStatus, OkrStatusRule } from "@/types/okr-types";

// the value in its unit, the month that decided a status and the heading live in lib/okr.ts; the pages and the
// mail's capture script (tests/bookdesk/okr/fixtures/capture_page_figures.mjs) keep importing them from here
export { decidedIn, formatUnit, headline, judgedAgainst, judgedValue } from "@/lib/okr";

const LABEL = "Objectives and key results";

/** On track is the success tone, behind the warning, breached is red; unknown is plain. */
export function StatusBadge({ status }: { status: OkrStatus }) {
  if (status === "breached")
    return (
      <Badge variant="destructive" className="shrink-0">
        {STATUS_TEXT.breached}
      </Badge>
    );
  if (status === "behind") return <Badge className="shrink-0 bg-[var(--warning)] text-[var(--warning-foreground)]">{STATUS_TEXT.behind}</Badge>;
  if (status === "on_track") return <Badge className="shrink-0 bg-[var(--success)] text-[var(--success-foreground)]">{STATUS_TEXT.on_track}</Badge>;
  return (
    <Badge variant="outline" className="shrink-0">
      {STATUS_TEXT[status]}
    </Badge>
  );
}

function ruleSentence(f: Fmt, kr: OkrKeyResultResult): string {
  const rule: OkrStatusRule = kr.status_rule;
  const v = (x: number | undefined) => formatUnit(f, kr.unit, x, kr.digits);
  const span = rule.months === 1 ? `at ${f.month(kr.as_of)}` : `over the last ${rule.months} months${rule.judge === "mean" ? ", on their mean" : ", each"}`;
  if (rule.kind === "glide") {
    const expected = kr.judged[kr.judged.length - 1]?.expected;
    // the line the status is judged on: its mean over the judged months for a rule on their mean, as the heading and the tile
    const line =
      rule.judge === "mean" && kr.judged.length > 1
        ? `${v(judgedAgainst(kr) ?? undefined)} on the mean of the ${kr.judged.length} months`
        : `${v(expected ?? undefined)} now`;
    // a share's tolerance is a gap between two shares: points, as the heading writes it
    const tolerance = kr.unit === "share" && rule.tolerance !== undefined ? `${f.num(rule.tolerance * 100, kr.digits ?? 1)} points` : v(rule.tolerance);
    return `Judged ${span} against the straight line from the baseline to the targets, ${line}: on track at or ${
      kr.direction === "higher" ? "above" : "below"
    } the line, breached more than ${tolerance} ${kr.direction === "higher" ? "below" : "above"} it, otherwise behind.`;
  }
  const better = kr.direction === "higher" ? "at or above" : "at or below";
  const worse = kr.direction === "higher" ? "at or below" : "at or above";
  return `Judged ${span}: on track ${better} ${v(rule.on_track_at)}, breached ${worse} ${v(rule.breached_at)}, otherwise behind.`;
}

function filterWords(filters: OkrFilter[] | undefined): string {
  const parts: string[] = [];
  for (const x of filters ?? []) {
    if (x.equals !== undefined) parts.push(`${x.column} = ${String(x.equals)}`);
    if (x.in !== undefined) parts.push(`${x.column} in (${x.in.map(String).join(", ")})`);
    if (x.not_in !== undefined) parts.push(`${x.column} not in (${x.not_in.map(String).join(", ")})`);
    if (x.gte !== undefined) parts.push(`${x.column} >= ${x.gte}`);
    if (x.lte !== undefined) parts.push(`${x.column} <= ${x.lte}`);
    if (x.like !== undefined) parts.push(`${x.column} like ${x.like}`);
  }
  return parts.join(" and ");
}

function sideWords(side: OkrSide, point: boolean): string {
  const where = side.filters?.length ? ` where ${filterWords(side.filters)}` : "";
  const how = point
    ? ""
    : side.aggregate === "mean"
      ? ", averaged over the window"
      : side.aggregate === "last"
        ? ", last month of the window"
        : ", summed over the window";
  return `${side.column}${where}${how}`;
}

function Measured({ kr }: { kr: OkrKeyResultResult }) {
  const f = kr.formula;
  const point = f.window.kind === "point";
  const params = Object.entries(kr.resolved_parameters)
    .map(([k, v]) => `${k} = ${String(v)}`)
    .join(", ");
  const rows: [string, string][] = [
    ["Query", `${f.query}${params ? ` (${params})` : ""}`],
    ["Rows kept", f.filters?.length ? filterWords(f.filters) : "all rows"],
  ];
  if (f.kind === "measure" && f.measure) rows.push(["Measure", sideWords(f.measure, point)]);
  if (f.kind === "ratio" && f.numerator && f.denominator) {
    rows.push(["Numerator", sideWords(f.numerator, point)]);
    rows.push(["Denominator", sideWords(f.denominator, point)]);
  }
  rows.push([
    "Window",
    `${point ? "the as-of month" : f.window.kind === "year_to_date" ? "January to the as-of month" : `the last ${f.window.months} months`}${f.month_column ? `, month in ${f.month_column}` : ", chosen by the parameters"}${f.scale && f.scale !== 1 ? `, scaled by ${f.scale}` : ""}`,
  ]);
  return (
    <dl className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-[max-content_1fr]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="font-mono">{v}</dd>
        </div>
      ))}
      {kr.agent && (
        <div className="contents">
          <dt className="text-muted-foreground">Evidence</dt>
          <dd>
            <Link to="/findings" className="underline underline-offset-4">
              {label(kr.agent)} findings
            </Link>
          </dd>
        </div>
      )}
    </dl>
  );
}

function KeyResultPanel({ kr }: { kr: OkrKeyResultResult }) {
  const f = useFmt();
  const value = formatUnit(f, kr.unit, kr.value, kr.digits);
  const sameMonth = kr.baseline.as_of === kr.as_of;
  const series = kr.series.filter((s) => s.value !== null);
  // AppKit draws a null or missing y value as zero; NaN is a number it passes through, and ECharts draws it as a gap.
  // A month before the baseline has no expected value, and a month the query did not answer has no value.
  const gap = (v: number | null | undefined): number => (v === null || v === undefined ? Number.NaN : v);
  const sparkRows = kr.series.map((s) => ({ month: s.month, value: gap(s.value), expected: gap(s.expected) }));
  const showExpected = kr.status_rule.kind === "glide" && kr.series.some((s) => s.expected !== undefined && s.expected !== null);
  const targets = [...kr.targets].sort((a, b) => a.horizon.localeCompare(b.horizon));
  const last = targets[targets.length - 1];
  return (
    <Panel
      message={headline(f, kr)}
      subject={`${kr.key.toUpperCase()}. ${kr.direction === "higher" ? "Higher is better" : "Lower is better"}; baseline ${f.month(kr.baseline.as_of)}${sameMonth ? " (the window's end: the series shows no earlier value yet)" : ""}`}
      source={kr.formula.query}
      actions={<StatusBadge status={kr.status} />}
    >
      <div className="space-y-6">
        <KpiRow columns={4}>
          <Kpi label="Now" value={value} period={f.month(kr.as_of)} />
          {!sameMonth && <Kpi label="Baseline" value={formatUnit(f, kr.unit, kr.baseline.value, kr.digits)} period={f.month(kr.baseline.as_of)} />}
          <Kpi
            label={
              kr.status_rule.kind === "glide"
                ? kr.status_rule.judge === "mean" && kr.judged.length > 1
                  ? `The line, ${kr.judged.length}-month mean`
                  : "The line now"
                : "On track at"
            }
            value={formatUnit(f, kr.unit, kr.status_rule.kind === "glide" ? judgedAgainst(kr) : kr.status_rule.on_track_at, kr.digits)}
            period={kr.status_rule.kind === "glide" ? f.month(kr.as_of) : `breached at ${formatUnit(f, kr.unit, kr.status_rule.breached_at, kr.digits)}`}
          />
          {targets.slice(sameMonth ? 0 : -1).map((t) => (
            <Kpi key={t.horizon} label={`Target ${f.month(t.horizon)}`} value={formatUnit(f, kr.unit, t.value, kr.digits)} />
          ))}
        </KpiRow>
        {kr.progress !== null && kr.progress > 0 && (kr.status === "on_track" || kr.status === "at_baseline") && last && (
          <div className="space-y-1">
            <Progress
              value={Math.round(kr.progress * 100)}
              aria-label={`Progress toward ${formatUnit(f, kr.unit, last.value, kr.digits)} by ${f.month(last.horizon)}`}
            />
            <p className="text-xs text-muted-foreground">
              {f.pct(kr.progress, 0)} of the way from {formatUnit(f, kr.unit, kr.baseline.value, kr.digits)} at {f.month(kr.baseline.as_of)} to{" "}
              {formatUnit(f, kr.unit, last.value, kr.digits)} by {f.month(last.horizon)}
            </p>
          </div>
        )}
        {series.length >= 2 && (
          <div className="space-y-1">
            <p className="text-xs text-muted-foreground">
              {f.month(kr.series[0]?.month)} to {f.month(kr.as_of)}
              {showExpected ? ", with the line from the baseline to the targets" : ""}
              {kr.formula.window.kind === "year_to_date" ? "; a year-to-date sum that starts again each January" : ""}
            </p>
            <MonthLine
              rows={sparkRows}
              keys={showExpected ? ["value", "expected"] : ["value"]}
              labels={{ value: kr.title, expected: "The line to the targets" }}
              height={160}
              palette="ours"
              yMin="nice"
              format={(v) => formatUnit(f, kr.unit, v, kr.digits)}
              legend={showExpected}
            />
          </div>
        )}
        {series.length < 2 && !kr.error && (
          <p className="text-xs text-muted-foreground">
            No monthly history: the query is a snapshot of the whole window, so the value is the same whichever month is judged.
          </p>
        )}
        <p className="max-w-prose text-sm text-muted-foreground">{ruleSentence(f, kr)}</p>
        <details className="rule pt-3 text-sm leading-normal">
          <summary className="cursor-pointer font-medium">How this is measured</summary>
          <div className="mt-3 space-y-3">
            <p className="max-w-prose">{kr.how_to_read}</p>
            <Measured kr={kr} />
            {(kr.caveats.length > 0 || kr.stale_inputs) && (
              <div className="space-y-1">
                <p className="text-xs font-medium text-muted-foreground">Caveats</p>
                <ul className="list-disc space-y-1 pl-5 text-xs text-muted-foreground">
                  {/* an input the book holds fixed while the market moved: a caveat on the reading, not a warning (CAU-2197) */}
                  {kr.stale_inputs && (
                    <li className="max-w-prose">
                      <span className="font-medium">Held fixed in the book.</span> {kr.stale_inputs}
                    </li>
                  )}
                  {kr.caveats.map((c) => (
                    <li key={c} className="max-w-prose">
                      {c}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {kr.error && <p className="text-xs text-muted-foreground">The query did not answer: {kr.error}</p>}
          </div>
        </details>
      </div>
    </Panel>
  );
}

function statusCounts(krs: OkrKeyResultResult[]): Record<OkrStatus, number> {
  const out: Record<OkrStatus, number> = { on_track: 0, behind: 0, breached: 0, at_baseline: 0, unknown: 0 };
  for (const k of krs) out[k.status] += 1;
  return out;
}

function countsSentence(f: Fmt, krs: OkrKeyResultResult[]): string {
  const c = statusCounts(krs);
  const parts = [
    c.on_track && `${f.int(c.on_track)} on track`,
    c.behind && `${f.int(c.behind)} behind`,
    c.breached && `${f.int(c.breached)} breached`,
    c.at_baseline && `${f.int(c.at_baseline)} at the baseline`,
    c.unknown && `${f.int(c.unknown)} not measured`,
  ]
    .filter(Boolean)
    .join(", ");
  return `${f.int(krs.length)} key results: ${parts}`;
}

/** The domain's objective and key results; the body of the OKR page. */
export function OkrView({ domain }: { domain: string }) {
  const { key } = useBank();
  const f = useFmt();
  const q = useQuery({ queryKey: ["okr", key, domain], queryFn: () => getJson<OkrDomainResult>(`/api/okr/${encodeURIComponent(domain)}`, key) });
  if (q.isPending) return <Loading lines={6} />;
  if (q.error) return <ErrorState message={(q.error as Error).message} action={{ label: "Try again", onClick: () => void q.refetch() }} />;
  const d = q.data!;
  return (
    <>
      <Panel message={countsSentence(f, d.key_results)} subject={`The objective, judged as of ${f.month(d.as_of)}`}>
        <p className="max-w-prose text-sm">{d.objective}</p>
      </Panel>
      {d.key_results.map((kr) => (
        <KeyResultPanel key={kr.key} kr={kr} />
      ))}
      <Panel message="What stands in the way" subject="The impediments the key results run into, from the domain's OKR note">
        <ul className="divide-y text-sm">
          {d.impediments.map((i) => (
            <li key={i} className="max-w-prose py-2">
              {i}
            </li>
          ))}
        </ul>
      </Panel>
    </>
  );
}

export function OkrPage() {
  const { domain = "" } = useParams();
  const { bank, key } = useBank();
  const f = useFmt();
  const list = useQuery({ queryKey: ["okr", key], queryFn: () => getJson<OkrDomainSummary[]>("/api/okr", key), staleTime: Infinity });
  const summary = list.data?.find((d) => d.domain === domain);
  return (
    <Page
      question={summary ? `${summary.title}: where does the bank stand against the plan?` : LABEL}
      lead={
        summary
          ? `Each key result with where it stands at ${f.month(bank.window.to)}, the target it is judged against, its last twelve months and how it is measured.`
          : undefined
      }
      aside={
        summary && (
          <Link to={summary.page} className="text-sm underline underline-offset-4">
            Back to {summary.title}
          </Link>
        )
      }
    >
      <OkrView domain={domain} />
    </Page>
  );
}

function DomainCard({ d }: { d: OkrDomainSummary }) {
  const { key } = useBank();
  const f = useFmt();
  const q = useQuery({ queryKey: ["okr", key, d.domain], queryFn: () => getJson<OkrDomainResult>(`/api/okr/${encodeURIComponent(d.domain)}`, key) });
  const krs = q.data?.key_results ?? [];
  return (
    <li className="min-w-0">
      <Link to={`/okr/${d.domain}`} className="tile h-full">
        <span className="text-base font-semibold leading-snug">{d.title}</span>
        <span className="text-sm text-muted-foreground">{d.objective}</span>
        <span className="rule mt-auto flex flex-col gap-1 pt-3">
          {q.isPending && <Loading lines={3} />}
          {q.error && <span className="text-xs text-[var(--destructive)]">Figures unavailable: {(q.error as Error).message}</span>}
          {q.data &&
            krs.map((k) => (
              <span key={k.key} className="flex items-center justify-between gap-3 text-xs">
                <span className="min-w-0 leading-snug">{k.title}</span>
                <StatusBadge status={k.status} />
              </span>
            ))}
          {q.data && <span className="pt-1 text-xs text-muted-foreground">{countsSentence(f, krs)}</span>}
        </span>
      </Link>
    </li>
  );
}

/** One tile per domain with the status of each key result. */
export function OkrIndexPage() {
  const { bank, key } = useBank();
  const f = useFmt();
  const list = useQuery({ queryKey: ["okr", key], queryFn: () => getJson<OkrDomainSummary[]>("/api/okr", key), staleTime: Infinity });
  return (
    <Page
      question={`What did ${bank.bankName} set out to do, and where does the book stand?`}
      lead={`One objective per domain and its key results, each with its status at ${f.month(bank.window.to)}; open a domain for the targets, the history and how each is measured.`}
    >
      {list.isPending && <Loading lines={6} />}
      {list.error && <ErrorState message={(list.error as Error).message} action={{ label: "Try again", onClick: () => void list.refetch() }} />}
      {list.data && (
        <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 @3xl/page:grid-cols-3">
          {list.data.map((d) => (
            <DomainCard key={d.domain} d={d} />
          ))}
        </ul>
      )}
    </Page>
  );
}

/** The link a domain page carries in its header. */
export function OkrLink({ domain }: { domain: string }) {
  return (
    <Link to={`/okr/${domain}`} className="text-sm underline underline-offset-4">
      {LABEL}
    </Link>
  );
}
