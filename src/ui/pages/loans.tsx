import { Page } from "@/components/page";
import { OkrLink } from "@/pages/okr";
import { Panel } from "@/components/panel";
import { QueryView } from "@/components/states";
import { MonthArea, MonthLine, keyed } from "@/components/charts";
import { useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { Kpi, KpiRow } from "@/components/kpi";
import { ident, last, pivot, pivotShare, sumBy } from "@/lib/pivot";
import { label, labelLower, n } from "@/lib/format";
import type { ReactNode } from "react";

/** Products drawn on their own in the delinquent-balance area; the rest fold into "other". */
const TOP_PRODUCTS = 5;

/** Every product key in the rows, in one fixed order, so each product keeps one colour on the page (`keyed`). */
const productOrder = (rows: { [k: string]: unknown }[]): string[] => [...new Set(rows.map((r) => ident(r["product"])))].sort();

export interface LoansProps {
  /** The page's question and the line under it, in the bank's words. */
  question: string;
  lead: string;
  /** The first panel: how the bank reads delinquency (by product, `DelinquencyByProductPanel`, or its own). */
  firstPanel: ReactNode;
  /** The bank's own panels after the loan book. */
  panels?: ReactNode;
}

/** Delinquency as a share of balance by product, month by month: the first panel of a bank that splits by product. */
export function DelinquencyByProductPanel() {
  const f = useFmt();
  const dq = useAnalyticsQuery("delinquency_by_underwriter_product_month");
  const productShare = pivotShare(dq.data ?? [], "month", "product", "delinquent_balance", "balance");
  const pLast = last(productShare.rows);
  return (
    <Panel
      message={
        pLast
          ? `${productShare.keys.map((k) => `${label(k)} ${f.pct(pLast[k], 2)}`).join("; ")} past due at ${f.month(pLast["month"])}`
          : "Delinquency by product"
      }
      subject="Share of balance thirty or more days past due, by product, per month"
      source="delinquency_by_underwriter_product_month"
    >
      <QueryView data={dq.data} loading={dq.loading} error={dq.error}>
        {() => (
          <MonthLine
            rows={productShare.rows}
            keys={productShare.keys}
            labels={productShare.labels}
            height={260}
            palette={keyed(productOrder(dq.data ?? []))}
            format={(v) => f.pct(v, 2)}
            yMin={0}
          />
        )}
      </QueryView>
    </Panel>
  );
}

export function LoansPage({ question, lead, firstPanel, panels }: LoansProps) {
  const { bank } = useBank();
  const f = useFmt();
  const byProduct = useAnalyticsQuery("loans_by_product_month");

  // the book at the window's last month, the same sums the landing tile and the overview show
  const bookAt = (byProduct.data ?? []).filter((r) => r["month"] === bank.window.to);
  const bookBalance = sumBy(bookAt, "balance");
  const bookDelinquent = sumBy(bookAt, "delinquent");
  const bookMode = "headline";
  // the stacked area keeps the largest books by delinquent balance and folds the rest into "other"
  const topProducts = [...bookAt]
    .sort((a, b) => n(b["delinquent"]) - n(a["delinquent"]))
    .slice(0, TOP_PRODUCTS)
    .map((r) => String(r["product"]));
  const prodWide = pivot(
    (byProduct.data ?? []).map((r) => ({ ...r, product: topProducts.includes(String(r["product"])) ? r["product"] : "other" })),
    "month",
    "product",
    "delinquent",
    { seriesOrder: [...topProducts, "other"] },
  );

  // the month the past-due stack peaked, and the book that carried most of it: the title names the spike (CAU-2197)
  const stackTotal = (r: Record<string, unknown>) => prodWide.keys.reduce((s, k) => s + n(r[k]), 0);
  const stackPeak = [...prodWide.rows].sort((a, b) => stackTotal(b) - stackTotal(a))[0];
  const peakLead = stackPeak ? [...prodWide.keys].filter((k) => k !== "other").sort((a, b) => n(stackPeak[b]) - n(stackPeak[a]))[0] : undefined;
  const peakNote =
    stackPeak && peakLead && stackPeak["month"] !== bank.window.to
      ? `, against a peak of ${f.money(stackTotal(stackPeak), bookMode)} in ${f.month(stackPeak["month"])}, led by ${labelLower(peakLead)}`
      : "";

  return (
    <Page question={question} aside={<OkrLink domain="loans" />} lead={lead}>
      {firstPanel}

      <Panel
        message={
          bookAt.length
            ? `${f.money(bookBalance, bookMode)} of loans at ${f.month(bank.window.to)}; ${f.money(bookDelinquent, bookMode)} past due (${f.pct(bookDelinquent / Math.max(bookBalance, 1), 2)})${peakNote}`
            : "The loan book"
        }
        subject={`Balance thirty or more days past due, ${bank.currency}, stacked by product; the ${TOP_PRODUCTS} largest books, the rest as other`}
        source="loans_by_product_month"
      >
        <QueryView data={byProduct.data} loading={byProduct.loading} error={byProduct.error}>
          {() => (
            <div className="space-y-6">
              <KpiRow columns={3}>
                <Kpi label="Loans outstanding" value={f.money(bookBalance, bookMode)} period={`At ${f.month(bank.window.to)}`} />
                <Kpi
                  label="Past due"
                  value={f.pct(bookDelinquent / Math.max(bookBalance, 1), 2)}
                  period={`Of the balance at ${f.month(bank.window.to)}`}
                  comparison={f.money(bookDelinquent)}
                  tone="bad"
                />
                <Kpi label="Charged off" value={f.money(sumBy(bookAt, "charged_off"))} period={`In ${f.month(bank.window.to)}`} tone="bad" />
              </KpiRow>
              <MonthArea
                rows={prodWide.rows}
                keys={prodWide.keys}
                labels={prodWide.labels}
                height={280}
                palette={keyed(productOrder(byProduct.data ?? []))}
                format={(v) => f.money(v)}
              />
            </div>
          )}
        </QueryView>
      </Panel>

      {panels}
    </Page>
  );
}
