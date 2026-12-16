import { Page } from "@/components/page";
import { OkrLink } from "@/pages/okr";
import { Panel } from "@/components/panel";
import { Kpi, KpiRow } from "@/components/kpi";
import { QueryView } from "@/components/states";
import { MonthLine, highlight } from "@/components/charts";
import { useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { label, labelLower, n } from "@/lib/format";
import { ident, last, pivot } from "@/lib/pivot";
import { growthByOrigin, lastRun } from "@/lib/rates";
import type { ReactNode } from "react";

export interface DepositsProps {
  /** The page's question and the line under it, in the bank's words. */
  question: string;
  lead: string;
  /** The rate key of the bank's own product in `interest_rates`, drawn in its colour, and what the subject calls it. */
  ownRate: string;
  ownRateName: string;
  /** The `interest_rates` key of the central bank's policy rate (the ECB deposit rate, Fed funds): the panel's headline. */
  policyRate: string;
  /** The rate keys the chart draws, in legend order (`pivot`'s seriesOrder): the policy rate and the deposit rates. */
  rateOrder: string[];
  /** The bank's own panels, between the net flow and the rates. */
  panels?: ReactNode;
  /**
   * A query of month, origin and balance, for a bank that grew by acquisition: the headline then says what the
   * acquired books hold and what legacy and new customers grew.
   */
  growthQuery?: string;
}

export function DepositsPage({ question, lead, ownRate, ownRateName, policyRate, rateOrder, panels, growthQuery }: DepositsProps) {
  const { bank } = useBank();
  const f = useFmt();
  const book = useAnalyticsQuery("deposits_by_product_month");
  const flows = useAnalyticsQuery("deposit_net_flow_by_product_month");
  const rates = useAnalyticsQuery("interest_rates");
  const byOrigin = useAnalyticsQuery(growthQuery ?? "deposits_by_product_month", null, { enabled: Boolean(growthQuery) });
  const split = growthQuery ? growthByOrigin(byOrigin.data ?? []) : null;

  // the book at the window's last month, the same sum the landing tile and the overview show
  const bookWide = pivot(book.data ?? [], "month", "product", "balance");
  const bookAt = bookWide.rows.find((r) => r["month"] === bank.window.to);
  const bookFirst = bookWide.rows[0];
  const bookTotal = (row: typeof bookAt) => (row ? bookWide.keys.reduce((s, p) => s + n(row[p]), 0) : 0);
  const bookNow = bookTotal(bookAt);
  const bookStart = bookTotal(bookFirst);
  const bookMode = "headline";
  const largestProduct = bookAt ? [...bookWide.keys].sort((a, b) => n(bookAt[b]) - n(bookAt[a]))[0] : undefined;
  const flowWide = pivot(flows.data ?? [], "month", "product", "net_flow");
  // only the rates the bank lists are drawn: a loan index (SOFR, prime) is not a deposit benchmark (CAU-2197)
  const rateWide = pivot(
    (rates.data ?? []).filter((r) => rateOrder.includes(String(r["rate_key"]))),
    "month",
    "rate_key",
    "rate_pct",
    { seriesOrder: rateOrder },
  );
  const rateLast = last(rateWide.rows);
  // the policy rate's last run of moves, against what the bank's own rate did meanwhile (CAU-2197: the 2026 hikes)
  const run = lastRun(rateWide.rows.map((r) => ({ month: String(r["month"]), value: n(r[ident(policyRate)]) })));
  const ownNow = n(rateLast?.[ident(ownRate)]);
  const ownBefore = run ? n(rateWide.rows.find((r) => r["month"] === run.fromMonth)?.[ident(ownRate)]) : ownNow;
  // the spread of the policy rate over the bank's own rate before the run and now, and what the change is worth a year
  // on the product's balance at the window end, before any outflow
  const spreadBefore = run ? run.from - ownBefore : 0;
  const spreadNow = run ? run.to - ownNow : 0;
  const ownBalance = n(bookAt?.[ident(ownRate)]);
  // two significant figures: "about € 1,1 mln.", "about $340K", not four figures beside "about"
  const twoFigures = (v: number) => (v === 0 ? 0 : Number(v.toPrecision(2)));
  const spreadValue = twoFigures((ownBalance * (spreadNow - spreadBefore)) / 100);
  const points = (v: number) => new Intl.NumberFormat(f.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v);
  const STEPS = ["", "one step", "two steps", "three steps", "four steps"];
  const worst = [...(flows.data ?? [])].sort((a, b) => n(a["net_flow"]) - n(b["net_flow"]))[0];
  const worstKey = worst ? String(worst["product"]) : "";

  return (
    <Page question={question} lead={lead} aside={<OkrLink domain="deposits" />}>
      <Panel
        message={
          bookAt
            ? `${f.money(bookNow, bookMode)} on deposit at ${f.month(bank.window.to)}, ${bookNow >= bookStart ? "up" : "down"} ${f.pct(Math.abs(bookNow - bookStart) / Math.max(bookStart, 1))} over the window${
                split && split.acquired > 0
                  ? `: the acquired books hold ${f.money(split.acquired, bookMode)}, and legacy and new customers ${split.ownGrowth >= 0 ? "grew" : "shrank"} ${f.pct(Math.abs(split.ownGrowth))}`
                  : ""
              }`
            : "The deposit book"
        }
        subject={`Month-end balance, ${bank.currency}`}
        source="deposits_by_product_month"
      >
        <QueryView data={book.data} loading={book.loading} error={book.error}>
          {() => (
            <KpiRow columns={3}>
              <Kpi
                label="On deposit"
                value={f.money(bookNow, bookMode)}
                period={`At ${f.month(bank.window.to)}`}
                comparison={`${f.money(bookStart, bookMode)} at ${f.month(bank.window.from)}`}
              />
              <Kpi
                label="Largest product"
                value={largestProduct ? label(largestProduct) : ""}
                period={`At ${f.month(bank.window.to)}`}
                comparison={
                  bookAt && largestProduct
                    ? `${f.money(n(bookAt[largestProduct]), bookMode)}, ${f.pct(n(bookAt[largestProduct]) / Math.max(bookNow, 1))} of the book`
                    : undefined
                }
              />
              <Kpi label="Products" value={f.int(bookWide.keys.length)} period="With a balance in the window" />
            </KpiRow>
          )}
        </QueryView>
      </Panel>

      <Panel
        message={
          worst
            ? `Largest monthly outflow: ${f.money(-n(worst["net_flow"]))} from ${labelLower(worstKey)} in ${f.month(worst["month"])}`
            : "Net flow by product"
        }
        subject={`Net flow per month by product, ${bank.currency}, interest and closing payouts excluded`}
        source="deposit_net_flow_by_product_month"
      >
        <QueryView data={flows.data} loading={flows.loading} error={flows.error}>
          {() => (
            <MonthLine
              rows={flowWide.rows}
              keys={flowWide.keys}
              labels={flowWide.labels}
              height={280}
              palette={highlight(worstKey)}
              format={(v) => f.money(v)}
            />
          )}
        </QueryView>
      </Panel>

      {panels}

      <Panel
        message={
          run
            ? `${label(policyRate)} ${run.direction > 0 ? "rose" : "fell"} from ${f.pctPoints(run.from)} to ${f.pctPoints(run.to)} ${
                run.moves === 1
                  ? `in ${f.month(run.lastMove)}`
                  : `in ${STEPS[run.moves] ?? `${f.int(run.moves)} steps`}, ${f.month(run.firstMove)} to ${f.month(run.lastMove)}`
              }; the ${ownRateName} rate ${ownNow === ownBefore ? "holds at" : "moved to"} ${f.pctPoints(ownNow)}, so its spread to the policy rate ${
                Math.abs(spreadNow) >= Math.abs(spreadBefore) ? "widened" : "narrowed"
              } from ${points(spreadBefore)} to ${points(spreadNow)} points`
            : "Rates over the window"
        }
        subject={`Percent per year, month by month; the bank's own ${ownRateName} rate carries its colour${
          run && ownBalance > 0 && Math.abs(spreadValue) >= 1
            ? `. On the ${f.money(ownBalance, bookMode)} ${ownRateName} book the change in spread is worth about ${f.money(Math.abs(spreadValue), bookMode)} a year ${spreadValue > 0 ? "to" : "against"} the bank if the money earns the policy rate, before any outflow`
            : ""
        }`}
        source="interest_rates"
      >
        <QueryView data={rates.data} loading={rates.loading} error={rates.error}>
          {() => (
            <MonthLine
              rows={rateWide.rows}
              keys={rateWide.keys}
              labels={rateWide.labels}
              height={260}
              palette={highlight(ownRate)}
              format={(v) => f.pctPoints(v, 2)}
            />
          )}
        </QueryView>
      </Panel>
    </Page>
  );
}
