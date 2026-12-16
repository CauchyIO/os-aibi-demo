/** Cauchy Bank's own panel on the deposits page: the savings rate against the market, and the flow it moved. */

import { Panel } from "@/components/panel";
import { QueryView } from "@/components/states";
import { MonthLine } from "@/components/charts";
import { useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { label, n } from "@/lib/format";

export function SavingsGapPanel() {
  const { bank } = useBank();
  const f = useFmt();
  const gap = useAnalyticsQuery("savings_flow_vs_rate_gap");
  const gapRows = gap.data ?? [];
  const gapMax = gapRows.length ? Math.max(...gapRows.map((r) => n(r["rate_gap"]))) : 0;
  const gapMonth = gapRows.find((r) => n(r["rate_gap"]) >= gapMax - 1e-9)?.["month"];
  return (
    <Panel
      message={
        gapRows.length
          ? `The gap to the market opened to ${f.num(gapMax, 2)} points in ${f.month(gapMonth)}, and savings flow turned the same month`
          : "Savings rate against the market"
      }
      subject="Savings net flow and the two rates, per month"
      source="savings_flow_vs_rate_gap"
    >
      <QueryView data={gap.data} loading={gap.loading} error={gap.error}>
        {(rows) => (
          <div className="grid grid-cols-1 gap-6 @3xl/page:grid-cols-2">
            <div className="space-y-1">
              <p className="text-xs text-muted-foreground">Savings net flow, {bank.currency}</p>
              <MonthLine
                rows={rows.map((r) => ({ month: r["month"], net_flow: n(r["net_flow"]) }))}
                keys={["net_flow"]}
                labels={{ net_flow: "Net flow" }}
                height={220}
                palette="ours"
                format={(v) => f.money(v)}
              />
            </div>
            <div className="space-y-1">
              <p className="text-xs text-muted-foreground">Savings rate, percent per year</p>
              <MonthLine
                rows={rows.map((r) => ({ month: r["month"], cauchy_savings_rate: n(r["savings_rate"]), competitor_rate: n(r["market_rate"]) }))}
                keys={["cauchy_savings_rate", "competitor_rate"]}
                labels={{ cauchy_savings_rate: "Cauchy savings rate", competitor_rate: label("market_savings") }}
                height={220}
                palette="ours-vs-market"
                format={(v) => f.pctPoints(v, 2)}
              />
            </div>
          </div>
        )}
      </QueryView>
    </Panel>
  );
}
