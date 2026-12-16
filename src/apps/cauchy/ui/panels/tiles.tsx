/** The landing tiles of Cauchy Bank's own pages: the figure each page leads with, for the window's last month. */

import { slotOf, TileFigure } from "@/pages/home";
import { useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { sumBy } from "@/lib/pivot";

export function PrimaryBankTile() {
  const { bank } = useBank();
  const f = useFmt();
  const asOf = bank.window.to;
  const month = f.month(asOf);
  const adoption = useAnalyticsQuery("payment_adoption_by_month");
  const adoptionAt = (adoption.data ?? []).find((r) => r["month"] === asOf);
  return (
    <TileFigure
      slot={slotOf(adoption, Boolean(adoptionAt), () => ({ value: f.int(adoptionAt!["cumulative"]), label: `payment accounts opened by ${month}` }))}
    />
  );
}

export function MortgagesTile() {
  const { bank } = useBank();
  const f = useFmt();
  const cohort = useAnalyticsQuery("interest_only_cohort", { as_of: bank.window.to });
  const pastAow = (cohort.data ?? []).filter((r) => r["cohort"] === "past pension age at maturity" && r["maturity_period"] !== "after 2045");
  return (
    <TileFigure
      slot={slotOf(cohort, Boolean(cohort.data), () => ({
        value: f.money(sumBy(pastAow, "exposure")),
        label: `interest-only still outstanding at ${f.month(bank.window.to)}, maturing by 2040 after pension age`,
      }))}
    />
  );
}
