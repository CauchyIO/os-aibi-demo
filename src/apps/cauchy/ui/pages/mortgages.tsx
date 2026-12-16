import { useNavigate } from "react-router";
import { Page } from "@/components/page";
import { OkrLink } from "@/pages/okr";
import { Panel } from "@/components/panel";
import { QueryView } from "@/components/states";
import { RowsTable } from "@/components/rows-table";
import { CategoryBars } from "@/components/charts";
import { useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { moneyScale, n } from "@/lib/format";
import { pivot, sumBy } from "@/lib/pivot";

const HORIZONS = ["by 2032", "2033 to 2038", "2039 to 2045", "after 2045"];

export function MortgagesPage() {
  const { bank } = useBank();
  const f = useFmt();
  const navigate = useNavigate();
  const cohort = useAnalyticsQuery("interest_only_cohort", { as_of: bank.window.to });
  const atRisk = useAnalyticsQuery("interest_only_affordability", { as_of: bank.window.to, limit: 500 });
  const labels = useAnalyticsQuery("energy_label_book", { as_of: bank.window.to });
  const resets = useAnalyticsQuery("rate_resets_ahead", { as_of: bank.window.to });

  const wide = pivot(cohort.data ?? [], "maturity_period", "cohort", "exposure", {
    order: HORIZONS,
    seriesOrder: ["past pension age at maturity", "working age at maturity"],
  });
  // every interest-only loan maturing past pension age matures by 2040 (the story check "CB-E3 ... by 2040"), so the
  // cohort's periods up to 2045 are the affordability test's horizon, and the page speaks of one: 2040 (CAU-2197)
  const pastAow = (cohort.data ?? []).filter((r) => r["cohort"] === "past pension age at maturity" && r["maturity_period"] !== "after 2045");
  const failing = (atRisk.data ?? []).filter((r) => n(r["payment_to_income"]) > 0.3);
  const aShare = labels.data ? n(labels.data.find((r) => r["energy_label"] === "A")?.["loans"]) / Math.max(sumBy(labels.data, "loans"), 1) : 0;
  const dToG = (labels.data ?? []).filter((r) => String(r["energy_label"]) >= "D");
  const labelRows = [...(labels.data ?? [])].sort((a, b) => String(a["energy_label"]).localeCompare(String(b["energy_label"])));
  const outstandingScale = moneyScale((atRisk.data ?? []).map((r) => r["outstanding"]));
  const resetScale = moneyScale((resets.data ?? []).map((r) => r["outstanding"]));

  return (
    <Page
      question="Which mortgage borrowers need a conversation before the loan does?"
      lead="The interest-only cohort by maturity and age, the affordability test, the energy-label book with its upgrade headroom, and the resets ahead."
      aside={<OkrLink domain="mortgages" />}
    >
      <Panel
        message={
          pastAow.length
            ? `${f.int(sumBy(pastAow, "loans"))} interest-only loans worth ${f.money(sumBy(pastAow, "exposure"))} still outstanding at ${f.month(bank.window.to)} mature by 2040 after the borrower reaches pension age`
            : "Interest-only cohort"
        }
        subject={`Outstanding on interest-only loans still live at ${f.month(bank.window.to)}, by maturity period and the borrower's age at maturity, ${bank.currency}`}
        source="interest_only_cohort"
      >
        <QueryView data={cohort.data} loading={cohort.loading} error={cohort.error}>
          {() => (
            <CategoryBars
              rows={wide.rows}
              x="maturity_period"
              keys={wide.keys}
              labels={wide.labels}
              categoryLabel={(c) => c.charAt(0).toUpperCase() + c.slice(1)}
              palette="cohorts"
              format={(v) => f.money(v)}
            />
          )}
        </QueryView>
      </Panel>
      <Panel
        message={
          atRisk.data
            ? `${f.int(failing.length)} of ${f.int(atRisk.data.length)} borrowers past pension age at maturity fail a 30% payment-to-income test on pension income`
            : "The affordability test"
        }
        subject={`Interest-only, maturing after pension age and by 2040; the payment is a 15-year annuity at today's 10-year rate. Worst first; open a row to see the customer.`}
        source="interest_only_affordability"
      >
        <QueryView data={atRisk.data} loading={atRisk.loading} error={atRisk.error}>
          {(rows) => (
            <RowsTable
              rows={rows}
              limit={12}
              expandable
              columns={[
                "customer_id",
                "last_name",
                "payment_to_income",
                "income_at_maturity",
                "outstanding",
                "age_at_maturity",
                "maturity_date",
                "intermediary",
              ]}
              format={{
                outstanding: (v) => f.money(v, outstandingScale),
                income_at_maturity: (v) => f.money(v, "full"),
                payment_to_income: (v) => f.pct(v, 0),
                maturity_date: (v) => f.date(v),
              }}
              onRowClick={(r) => navigate(`/customers/${r["customer_id"]}`)}
            />
          )}
        </QueryView>
      </Panel>
      <Panel
        message={
          labels.data
            ? `${f.pct(aShare)} of the book is label A; ${f.int(sumBy(dToG, "with_headroom"))} loans with label D to G have at least ${f.money(20000, "full")} of headroom at today's indexed value`
            : "Energy labels"
        }
        subject={`Loans, outstanding and headroom (80% of indexed value minus balance) by energy label, ${bank.currency}`}
        source="energy_label_book"
      >
        <QueryView data={labels.data} loading={labels.loading} error={labels.error}>
          {() => (
            <div className="grid grid-cols-1 gap-6 @3xl/page:grid-cols-2">
              <CategoryBars
                rows={labelRows}
                x="energy_label"
                keys={["outstanding", "headroom"]}
                labels={{ outstanding: "Outstanding", headroom: "Headroom" }}
                categoryLabel={(c) => `Label ${c}`}
                palette="ours-vs-market"
                format={(v) => f.money(v)}
              />
              <RowsTable
                rows={labelRows}
                columns={["energy_label", "loans", "outstanding", "avg_current_ltv", "with_headroom", "headroom"]}
                headers={{ energy_label: "Label" }}
                format={{ outstanding: (v) => f.money(v, "m"), headroom: (v) => f.money(v, "m"), avg_current_ltv: (v) => f.pct(v, 0) }}
              />
            </div>
          )}
        </QueryView>
      </Panel>
      <Panel
        message={
          resets.data?.length
            ? `${f.int(sumBy(resets.data, "loans"))} fixed-rate periods end within two years, ${f.int(sumBy(resets.data, "interest_only"))} of them on interest-only loans`
            : "Rate resets ahead"
        }
        subject="Mortgages leaving their fixed-rate period, by month, with the coupon they leave behind"
        source="rate_resets_ahead"
      >
        <QueryView data={resets.data} loading={resets.loading} error={resets.error} empty="No resets within two years">
          {(rows) => (
            <RowsTable
              rows={rows}
              limit={12}
              expandable
              columns={["reset_month", "loans", "outstanding", "avg_coupon_pct", "interest_only"]}
              format={{ reset_month: (v) => f.month(v), outstanding: (v) => f.money(v, resetScale), avg_coupon_pct: (v) => f.pctPoints(v) }}
            />
          )}
        </QueryView>
      </Panel>
    </Page>
  );
}
