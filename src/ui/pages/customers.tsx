import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { Badge, Input, Label } from "@databricks/appkit-ui/react";
import { Page } from "@/components/page";
import { OkrLink } from "@/pages/okr";
import { Panel } from "@/components/panel";
import { Kpi, KpiRow } from "@/components/kpi";
import { QueryView } from "@/components/states";
import { RowsTable } from "@/components/rows-table";
import { MonthArea } from "@/components/charts";
import { useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { label, n } from "@/lib/format";
import { pivot } from "@/lib/pivot";
import type { Row } from "@/types/api-types";

export interface CustomersProps {
  /** The columns of a customer's loans table: the loan terms the bank's book carries. */
  loanColumns: string[];
}

export function CustomersPage({ loanColumns }: CustomersProps) {
  const { customerId } = useParams();
  const [q, setQ] = useState("");
  const navigate = useNavigate();
  const { bank } = useBank();
  const search = useAnalyticsQuery("customer_search", { q: q.trim(), limit: 25 }, { enabled: q.trim().length >= 2 });

  if (customerId) return <Customer360 customerId={customerId} loanColumns={loanColumns} />;
  return (
    <Page question="Find a customer" lead="Search by last name or customer number. Every list on the desk links here." aside={<OkrLink domain="customers" />}>
      <div className="max-w-sm space-y-2">
        <Label htmlFor="customer-search">Last name or customer number</Label>
        <Input id="customer-search" placeholder={`For example ${bank.searchExample}`} value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
      </div>
      {q.trim().length >= 2 && (
        <Panel
          message={search.data ? `${search.data.length} ${search.data.length === 1 ? "match" : "matches"}` : "Searching"}
          subject={`Customers matching "${q.trim()}"`}
          source="customer_search"
          // a count of matches, not a finding to explain (CAU-2215)
          askable={false}
        >
          <QueryView
            data={search.data}
            loading={search.loading}
            error={search.error}
            empty="No customer matches"
            emptyHint="Try the last name on its own, or the full customer number."
          >
            {(rows) => (
              <RowsTable
                rows={rows}
                columns={["customer_id", "first_name", "last_name", "city", "segment", "distinct_products"]}
                onRowClick={(r) => navigate(`/customers/${r["customer_id"]}`)}
              />
            )}
          </QueryView>
        </Panel>
      )}
    </Page>
  );
}

const TOP_CATEGORIES = 5;

function Customer360({ customerId, loanColumns }: { customerId: string; loanColumns: string[] }) {
  const { bank } = useBank();
  const f = useFmt();
  const params = { customer_id: customerId };
  const profile = useAnalyticsQuery("customer_profile", params);
  const accounts = useAnalyticsQuery("customer_accounts", params);
  const loans = useAnalyticsQuery("customer_loans", params);
  const policies = useAnalyticsQuery("customer_policies", params);
  const spend = useAnalyticsQuery("customer_monthly_spend", params);
  const txns = useAnalyticsQuery("customer_recent_transactions", { ...params, limit: 40 });
  const p = profile.data?.[0];

  // the top spending categories by total, the rest folded into "other"
  const totals = new Map<string, number>();
  for (const r of spend.data ?? []) totals.set(String(r["category"]), (totals.get(String(r["category"])) ?? 0) + n(r["spend"]));
  const top = [...totals.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, TOP_CATEGORIES)
    .map(([c]) => c);
  const spendWide = pivot(
    (spend.data ?? []).map((r) => ({ ...r, category: top.includes(String(r["category"])) ? r["category"] : "other" })),
    "month",
    "category",
    "spend",
    { seriesOrder: [...top, "other"] },
  );
  const balanceMonth = (accounts.data ?? [])
    .map((r) => String(r["month"] ?? ""))
    .sort()
    .pop();
  const balance = (accounts.data ?? []).reduce((s, r) => s + n(r["end_balance"]), 0);
  const owed = (loans.data ?? []).reduce((s, r) => s + n(r["outstanding_balance"]), 0);
  const hasFraud = (txns.data ?? []).some((r) => r["is_fraud"]);
  const name = p ? `${p["first_name"]} ${p["last_name"]}` : `Customer ${customerId}`;

  return (
    <Page
      question={name}
      lead={
        p
          ? `${label(p["segment"])} customer in ${p["city"]} since ${f.date(p["customer_since"])}, ${p["partner_kind"] ? `via ${p["partner_name"]}` : "direct"}, ${f.int(p["distinct_products"])} products.`
          : "Everything the bank holds on one customer, and what they did with it."
      }
      asOf={balanceMonth}
    >
      <Panel
        message={p ? `${f.money(balance, "full")} on deposit, ${f.money(owed, "full")} owed` : "Customer"}
        subject={`Balances at ${f.month(balanceMonth ?? bank.window.to)} month end, ${bank.currency}`}
        source="customer_profile"
      >
        <QueryView
          data={profile.data}
          loading={profile.loading}
          error={profile.error}
          empty="No such customer"
          emptyHint="Check the customer number, or search by last name."
        >
          {(rows) => (
            <div className="space-y-4">
              <KpiRow>
                <Kpi label="Deposits" value={f.money(balance, "full")} period={`${f.month(balanceMonth ?? bank.window.to)} month end`} />
                <Kpi label="Owed on loans" value={f.money(owed, "full")} period={`${f.month(balanceMonth ?? bank.window.to)} month end`} />
                <Kpi label="Annual income" value={f.money(rows[0]?.["annual_income"], "full")} period="Declared" />
                <Kpi label="Credit score" value={f.int(rows[0]?.["credit_score"])} period={`Age ${rows[0]?.["age"]}`} />
              </KpiRow>
              {Boolean(p?.["is_business"] || p?.["has_positive_pay"] || p?.["churned_date"]) && (
                <div className="flex flex-wrap gap-2">
                  {p?.["is_business"] ? <Badge variant="secondary">Business</Badge> : null}
                  {p?.["has_positive_pay"] ? <Badge variant="outline">Positive Pay</Badge> : null}
                  {p?.["churned_date"] ? <Badge variant="destructive">Closed all deposit accounts {f.date(p["churned_date"])}</Badge> : null}
                </div>
              )}
            </div>
          )}
        </QueryView>
      </Panel>
      <div className="grid min-w-0 grid-cols-1 gap-6 @3xl/page:grid-cols-2">
        <Panel askable={false} message="Deposit accounts" subject={`Balance at the latest month end, ${bank.currency}`} source="customer_accounts">
          <QueryView data={accounts.data} loading={accounts.loading} error={accounts.error} empty="No deposit accounts">
            {(rows) => (
              <RowsTable
                rows={rows}
                columns={["product", "opened_date", "end_balance", "rate_pct"]}
                format={{ end_balance: (v) => f.money(v, "full"), opened_date: (v) => f.date(v), rate_pct: (v) => f.pctPoints(v) }}
              />
            )}
          </QueryView>
        </Panel>
        <Panel askable={false} message="Loans" subject={`Outstanding at the latest month end, ${bank.currency}`} source="customer_loans">
          <QueryView data={loans.data} loading={loans.loading} error={loans.error} empty="No loans">
            {(rows) => (
              <RowsTable
                rows={rows}
                columns={loanColumns}
                format={{ outstanding_balance: (v) => f.money(v, "full"), maturity_date: (v) => f.date(v), interest_rate_pct: (v) => f.pctPoints(v) }}
              />
            )}
          </QueryView>
        </Panel>
      </div>
      <div className="grid min-w-0 grid-cols-1 gap-6 @3xl/page:grid-cols-2">
        <Panel askable={false} message="Insurance policies" subject={`Annual premium, ${bank.currency}`} source="customer_policies">
          <QueryView data={policies.data} loading={policies.loading} error={policies.error} empty="No policies" emptyHint="A cross-sell opening.">
            {(rows) => (
              <RowsTable
                rows={rows}
                columns={["product", "start_date", "annual_premium", "channel", "status"]}
                format={{ annual_premium: (v) => f.money(v, "full"), start_date: (v) => f.date(v) }}
              />
            )}
          </QueryView>
        </Panel>
        <Panel
          askable={false}
          message="Spending by category"
          subject={`Debits on transactional accounts per month, ${bank.currency}; the ${TOP_CATEGORIES} largest categories, the rest as other`}
          source="customer_monthly_spend"
        >
          <QueryView
            data={spend.data}
            loading={spend.loading}
            error={spend.error}
            empty="No spending ledger for this customer"
            emptyHint="Spending is recorded on payment and checking accounts only."
          >
            {() => <MonthArea rows={spendWide.rows} keys={spendWide.keys} labels={spendWide.labels} height={240} format={(v) => f.money(v)} />}
          </QueryView>
        </Panel>
      </div>
      <Panel askable={false} message="Recent activity" subject="Newest first; month-end interest postings are left out" source="customer_recent_transactions">
        <QueryView data={txns.data} loading={txns.loading} error={txns.error} empty="No transactions">
          {(rows) => (
            <RowsTable
              rows={rows}
              columns={hasFraud ? ["ts", "product", "category", "counterparty", "amount", "is_fraud"] : ["ts", "product", "category", "counterparty", "amount"]}
              format={{ ts: (v) => f.when(v), amount: (v) => f.money(v, "full"), is_fraud: (v) => (v ? "Fraud" : "") }}
            />
          )}
        </QueryView>
      </Panel>
    </Page>
  );
}

export type { Row };
