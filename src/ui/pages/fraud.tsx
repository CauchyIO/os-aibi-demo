import { useNavigate } from "react-router";
import { Page } from "@/components/page";
import { OkrLink } from "@/pages/okr";
import { Panel } from "@/components/panel";
import { Kpi, KpiRow } from "@/components/kpi";
import { QueryView } from "@/components/states";
import { RowsTable } from "@/components/rows-table";
import { MonthArea, MonthBars, MonthLine, highlight } from "@/components/charts";
import { useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { label, labelLower, n, perThousand } from "@/lib/format";
import { ident, last, pivot, sumBy } from "@/lib/pivot";
import type { ReactNode } from "react";
import type { Row } from "@/types/api-types";

/** The fewest cases a month needs for its rate to headline the cohort chart: the fraud agent's own floor. */
const MIN_CASES = 5;

export interface FraudProps {
  /** The page's question, in the bank's words. */
  question: string;
  /** The fraud type family the cohort chart follows (`fraud_rate_by_cohort.family`). */
  family: string;
  /** Said after the cohort chart's subject, when the bank's series needs it ("" when not). */
  cohortNote: string;
  /** The cohorts in legend order (`pivot`'s seriesOrder). */
  cohortOrder: string[];
  /** The bank's own panels, between the type mix and the most recent cases. */
  panels?: ReactNode;
}

export function FraudPage({ question, family, cohortNote, cohortOrder, panels }: FraudProps) {
  const { bank } = useBank();
  const f = useFmt();
  const navigate = useNavigate();
  const monthly = useAnalyticsQuery("fraud_cases_by_month");
  const byType = useAnalyticsQuery("fraud_by_month_type");
  const recent = useAnalyticsQuery("fraud_cases_recent", { limit: 40 });
  const cohorts = useAnalyticsQuery("fraud_rate_by_cohort");

  const typeWide = pivot(byType.data ?? [], "month", "fraud_type", "cases");
  const typeLast = last(typeWide.rows);
  const topType = typeLast ? [...typeWide.keys].sort((a, b) => n(typeLast[b]) - n(typeLast[a]))[0] : undefined;
  const wave = waveOf(typeWide.rows, typeWide.keys);
  // the stack the type-mix chart draws: with a wave, its leading type and the rest summed as "other"; else every type
  const mix = wave
    ? {
        rows: typeWide.rows.map((r) => ({
          month: r["month"],
          [wave.top]: n(r[wave.top]),
          other: typeWide.keys.filter((k) => k !== wave.top).reduce((sum, k) => sum + n(r[k]), 0),
        })),
        keys: [wave.top, "other"],
        labels: { [wave.top]: typeWide.labels[wave.top] ?? label(wave.top), other: "Other types" },
      }
    : { rows: typeWide.rows, keys: typeWide.keys, labels: typeWide.labels };
  const peak = [...(monthly.data ?? [])].sort((a, b) => n(b["cases"]) - n(a["cases"]))[0];
  const latest = (monthly.data ?? []).find((r) => r["month"] === bank.window.to);
  const cohortRows = (cohorts.data ?? [])
    .filter((r) => r["family"] === family)
    .map((r) => ({ month: r["month"], cohort: r["cohort"], rate: n(r["cases_per_1000"]), cases: n(r["cases"]) }));
  const cohortWide = pivot(cohortRows, "month", "cohort", "rate", { seriesOrder: cohortOrder });
  // the peak a reader is told about has at least the agent's five cases: three cases on a few hundred new accounts is noise
  const cohortPeak = [...cohortRows].filter((r) => r.cases >= MIN_CASES).sort((a, b) => b.rate - a.rate)[0];

  return (
    <Page question={question} lead="Cases and amounts per month, the type mix, and the cohort that carries the spike." aside={<OkrLink domain="fraud" />}>
      <Panel
        message={peak ? `Peak month ${f.month(peak["month"])}: ${f.int(peak["cases"])} cases, ${f.money(peak["loss"])} lost` : "Fraud per month"}
        subject={`Cases per month; amounts after recovery, ${bank.currency}`}
        source="fraud_cases_by_month"
      >
        <QueryView data={monthly.data} loading={monthly.loading} error={monthly.error}>
          {(rows) => (
            <div className="grid grid-cols-1 gap-6 @3xl/page:grid-cols-[1fr_2fr]">
              <KpiRow columns={2}>
                <Kpi
                  label="Cases"
                  value={f.int(latest?.["cases"] ?? 0)}
                  period={`In ${f.month(bank.window.to)}`}
                  comparison={`${f.int(sumBy(rows, "cases"))} over the window`}
                />
                <Kpi
                  label="Lost after recovery"
                  value={f.money(latest?.["loss"] ?? 0)}
                  period={`In ${f.month(bank.window.to)}`}
                  comparison={`${f.money(sumBy(rows, "loss"))} over the window, ${f.pct(sumBy(rows, "recovered") / Math.max(sumBy(rows, "attempted"), 1))} of attempts recovered`}
                />
              </KpiRow>
              <MonthBars
                rows={rows.map((r) => ({ month: r["month"], cases: n(r["cases"]) }))}
                keys={["cases"]}
                labels={{ cases: "Cases" }}
                height={200}
                palette="bad"
                format={(v) => f.int(v)}
              />
            </div>
          )}
        </QueryView>
      </Panel>

      <Panel
        message={
          cohortPeak
            ? `${label(family)} cases on ${labelLower(cohortPeak.cohort)} peaked at ${f.num(cohortPeak.rate, 1)} ${perThousand(f.locale)} open accounts in ${f.month(cohortPeak.month)} (${f.int(cohortPeak.cases)} cases)`
            : `${label(family)} cases ${perThousand(f.locale)} open accounts`
        }
        subject={`${label(family)} cases ${perThousand(f.locale)} open accounts, by cohort${cohortNote}; the headline month has at least ${MIN_CASES} cases`}
        source="fraud_rate_by_cohort"
      >
        <QueryView data={cohorts.data} loading={cohorts.loading} error={cohorts.error}>
          {() => (
            <MonthLine
              rows={cohortWide.rows}
              keys={cohortWide.keys}
              labels={cohortWide.labels}
              height={240}
              palette={highlight(ident(cohortPeak?.cohort ?? ""), "bad")}
              format={(v) => f.num(v, 1)}
              yMin={0}
            />
          )}
        </QueryView>
      </Panel>

      <Panel
        message={
          wave
            ? `${
                wave.from === wave.to
                  ? `The ${f.month(wave.from)} spike`
                  : // "May to Jun 2026" when both months are in one year
                    `The ${wave.from.slice(0, 4) === wave.to.slice(0, 4) ? f.month(wave.from).replace(` ${wave.from.slice(0, 4)}`, "") : f.month(wave.from)} to ${f.month(wave.to)} wave`
              }: ${f.int(wave.cases)} cases, led by ${labelLower(wave.top)} (${f.int(wave.topCases)})`
            : topType && typeLast
              ? `${label(topType)} is the largest type at ${f.month(typeLast["month"])}, ${f.int(typeLast[topType])} cases`
              : "Cases by type"
        }
        subject="Cases per month, stacked by fraud type"
        source="fraud_by_month_type"
      >
        <QueryView data={byType.data} loading={byType.loading} error={byType.error}>
          {() => (
            // the type the title names in the fraud red of the bars above, every other type folded into one "Other types"
            // band, so no two legend swatches share a grey (CAU-2197, OA-171)
            <MonthArea
              rows={mix.rows}
              keys={mix.keys}
              labels={mix.labels}
              height={260}
              palette={wave ? (t, keys) => keys.map((k) => (k === wave.top ? t.bad : t.faint)) : undefined}
              format={(v) => f.int(v)}
            />
          )}
        </QueryView>
      </Panel>

      {panels}

      <Panel askable={false} message="The most recent cases" subject="Newest first; open a row to see the customer" source="fraud_cases_recent">
        <QueryView data={recent.data} loading={recent.loading} error={recent.error}>
          {(rows) => (
            <RowsTable
              rows={rows}
              limit={12}
              expandable
              columns={["month", "fraud_type", "amount", "loss_amount", "detected_by", "status", "last_name", "segment", "product"]}
              format={{ month: (v) => f.month(v), amount: (v) => f.money(v, "full"), loss_amount: (v) => f.money(v, "full") }}
              onRowClick={(r) => navigate(`/customers/${r["customer_id"]}`)}
            />
          )}
        </QueryView>
      </Panel>
    </Page>
  );
}

/**
 * The run of months around the busiest one where cases ran at twice the median month or more, with its leading type:
 * the title names the wave the stacked chart shows (CAU-2197). Null when no month reaches twice the median.
 */
function waveOf(rows: Row[], keys: string[]): { from: string; to: string; cases: number; top: string; topCases: number } | null {
  const totals = rows.map((r) => keys.reduce((s, k) => s + n(r[k]), 0));
  if (!totals.length) return null;
  const sorted = [...totals].sort((a, b) => a - b);
  const median = sorted[Math.floor(sorted.length / 2)] ?? 0;
  const peak = totals.indexOf(Math.max(...totals));
  const high = (i: number) => (totals[i] ?? 0) >= Math.max(2 * median, 1);
  if (!high(peak)) return null;
  let a = peak;
  let b = peak;
  while (a > 0 && high(a - 1)) a--;
  while (b < totals.length - 1 && high(b + 1)) b++;
  const inWave = rows.slice(a, b + 1);
  const byType = keys.map((k) => [k, inWave.reduce((s, r) => s + n(r[k]), 0)] as const).sort((x, y) => y[1] - x[1]);
  const [top, topCases] = byType[0] ?? ["", 0];
  return { from: String(rows[a]?.["month"]), to: String(rows[b]?.["month"]), cases: totals.slice(a, b + 1).reduce((s, x) => s + x, 0), top, topCases };
}
