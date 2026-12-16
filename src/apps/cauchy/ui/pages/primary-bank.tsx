import { useNavigate } from "react-router";
import { Page } from "@/components/page";
import { OkrLink } from "@/pages/okr";
import { Panel } from "@/components/panel";
import { Kpi, KpiRow } from "@/components/kpi";
import { QueryView } from "@/components/states";
import { RowsTable } from "@/components/rows-table";
import { MonthBars } from "@/components/charts";
import { useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { n } from "@/lib/format";
import { last } from "@/lib/pivot";

const MONTH_FROM = "2026-03";

export function PrimaryBankPage() {
  const { bank } = useBank();
  const f = useFmt();
  const navigate = useNavigate();
  const adoption = useAnalyticsQuery("payment_adoption_by_month");
  const cohorts = useAnalyticsQuery("adoption_vs_products");
  const candidates = useAnalyticsQuery("primary_bank_candidates", { as_of: bank.window.to, month_from: MONTH_FROM, limit: 100 });
  const candidateCount = useAnalyticsQuery("primary_bank_candidate_count", { as_of: bank.window.to, month_from: MONTH_FROM });
  const behaviour = useAnalyticsQuery("primary_bank_behaviour", { as_of: bank.window.to, month_from: MONTH_FROM });
  const byPartner = useAnalyticsQuery("candidates_by_partner", { as_of: bank.window.to, month_from: MONTH_FROM, limit: 15 });
  const adopters = cohorts.data?.find((r) => r["cohort"] === "payment account");
  const rest = cohorts.data?.find((r) => r["cohort"] === "no payment account");
  const lift = n(adopters?.["avg_other_products"]) - n(rest?.["avg_other_products"]);
  const b = behaviour.data?.[0];
  const lastMonth = last(adoption.data ?? []);
  const total = n(candidateCount.data?.[0]?.["candidates"]);

  // the title names the partner to call first; the customers with no intermediary on record are one row, said apart (CAU-2197)
  const NO_PARTNER = "no intermediary on record";
  const topPartner = (byPartner.data ?? []).find((r) => r["intermediary"] !== NO_PARTNER);
  const unrouted = (byPartner.data ?? []).find((r) => r["intermediary"] === NO_PARTNER);

  return (
    <Page
      question="Who is one step from making Cauchy Bank their main bank?"
      lead={`Payment accounts launched in May 2025. Who holds one, who actually uses it as their main account, and who holds several products but no payment account yet.`}
      aside={<OkrLink domain="primary-bank" />}
    >
      <Panel
        message={
          b ? `${f.int(b["holders"])} customers hold the payment account; ${f.int(b["primary_users"])} route their income into it` : "Holding against using"
        }
        subject={`Primary means income landed on the account in three of the six months to ${f.month(bank.window.to)}`}
        source="primary_bank_behaviour"
      >
        <QueryView data={cohorts.data} loading={cohorts.loading || behaviour.loading} error={cohorts.error ?? behaviour.error}>
          {() => (
            <KpiRow>
              <Kpi
                label="Use it as their income account"
                value={f.int(b?.["primary_users"])}
                period="Three of the last six months"
                comparison={`${f.int(b?.["dormant"])} never received income on it`}
              />
              <Kpi
                label="Other products held by adopters"
                value={f.num(adopters?.["avg_other_products"], 2)}
                period="Average per customer"
                comparison={`${f.num(rest?.["avg_other_products"], 2)} for customers without the account`}
                tone={lift >= 0 ? "good" : "watch"}
              />
              <Kpi label="Adopters who closed all deposit accounts" value={f.pct(adopters?.["churn_share"])} period="Since opening the account" />
              <Kpi
                label="Candidates to switch"
                value={candidateCount.data ? f.int(total) : "…"}
                period="Three or more other products, no account, no outflow"
              />
            </KpiRow>
          )}
        </QueryView>
      </Panel>
      <Panel
        message={
          lastMonth
            ? `${f.int(lastMonth["cumulative"])} payment accounts opened since May 2025; ${f.int(lastMonth["accounts_opened"])} in ${f.month(lastMonth["month"])}`
            : "Adoption by month"
        }
        subject="Payment accounts opened per month"
        source="payment_adoption_by_month"
      >
        <QueryView data={adoption.data} loading={adoption.loading} error={adoption.error}>
          {(rows) => (
            <MonthBars
              rows={rows.map((r) => ({ month: r["month"], opened: n(r["accounts_opened"]) }))}
              keys={["opened"]}
              labels={{ opened: "Accounts opened" }}
              height={240}
              palette="ours"
              format={(v) => f.int(v)}
            />
          )}
        </QueryView>
      </Panel>
      <Panel
        message={
          unrouted && topPartner
            ? `${f.int(unrouted["candidates"])} of the ${f.int(total)} candidates have no intermediary on record; no intermediary holds more than ${f.int(topPartner["candidates"])} (${String(topPartner["intermediary"])})`
            : topPartner
              ? `${capitalised(String(topPartner["intermediary"]))} holds the most candidates of any intermediary, ${f.int(topPartner["candidates"])} of ${f.int(total)}`
              : "Which intermediaries hold the candidates"
        }
        subject={`The top ${f.int(byPartner.data?.length ?? 15)} of ${f.int(byPartner.data?.[0]?.["partners"] ?? 0)} rows by candidates (the customers with no intermediary on record are one row), on the definition of the list below: three or more other products, no payment account, no money moved out since ${f.month(MONTH_FROM)}`}
        source="candidates_by_partner"
      >
        <QueryView data={byPartner.data} loading={byPartner.loading} error={byPartner.error}>
          {(rows) => (
            <RowsTable
              rows={rows}
              columns={["intermediary", "region_name", "customers", "adopters", "adoption_rate", "candidates"]}
              headers={{ intermediary: "Intermediary" }}
              format={{ adoption_rate: (v) => f.pct(v) }}
            />
          )}
        </QueryView>
      </Panel>
      <Panel
        message="The salary-switch list, ranked by how far the customer's segment has adopted"
        subject="Open a row to see the customer"
        source="primary_bank_candidates"
      >
        <QueryView data={candidates.data} loading={candidates.loading} error={candidates.error}>
          {(rows) => (
            <RowsTable
              rows={rows}
              limit={12}
              expandable
              total={total || rows.length}
              columns={["customer_id", "last_name", "segment", "age", "intermediary", "other_products", "annual_income", "segment_adoption_rate"]}
              format={{ annual_income: (v) => f.money(v, "full"), segment_adoption_rate: (v) => f.pct(v) }}
              onRowClick={(r) => navigate(`/customers/${r["customer_id"]}`)}
            />
          )}
        </QueryView>
      </Panel>
    </Page>
  );
}

/** A name at the start of a sentence takes a capital ("Van Salm"), as Dutch writes a prefix there. */
function capitalised(name: string): string {
  return name.charAt(0).toUpperCase() + name.slice(1);
}
