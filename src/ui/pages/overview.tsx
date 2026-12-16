import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { Page } from "@/components/page";
import { Panel } from "@/components/panel";
import { Kpi, KpiRow } from "@/components/kpi";
import { QueryView, ErrorState, Loading } from "@/components/states";
import { CategoryBars, MonthLine, highlight } from "@/components/charts";
import { SeverityBadge } from "@/components/severity";
import { getJson, useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { label, labelLower, n } from "@/lib/format";
import { inboxLine, threadNote, threads } from "@/lib/findings";
import { last, pivot } from "@/lib/pivot";
import { growthByOrigin } from "@/lib/rates";
import type { Finding } from "@/types/api-types";

/**
 * `growthQuery`: a query of month, origin and balance, for a bank that grew by acquisition; the deposits title then
 * says what the acquired books hold and what legacy and new customers grew.
 */
export function OverviewPage({ growthQuery }: { growthQuery?: string } = {}) {
  const { bank, key } = useBank();
  const f = useFmt();
  const kpi = useAnalyticsQuery("kpi_customers");
  const deposits = useAnalyticsQuery("deposits_by_product_month");
  const loans = useAnalyticsQuery("loans_by_product_month");
  const events = useAnalyticsQuery("story_events");
  const byOrigin = useAnalyticsQuery(growthQuery ?? "story_events", null, { enabled: Boolean(growthQuery) });
  const split = growthQuery ? growthByOrigin(byOrigin.data ?? []) : null;
  const findings = useQuery({ queryKey: ["findings", key], queryFn: () => getJson<Finding[]>("/api/agents/findings", key) });

  const k = kpi.data?.[0];
  const acquired = n(k?.["acquired"]);
  const dep = pivot(deposits.data ?? [], "month", "product", "balance");
  const depLast = last(dep.rows);
  const depFirst = dep.rows[0];
  const totalLast = dep.keys.reduce((s, p) => s + n(depLast?.[p]), 0);
  const totalFirst = dep.keys.reduce((s, p) => s + n(depFirst?.[p]), 0);
  const largest = [...dep.keys].sort((a, b) => n(depLast?.[b]) - n(depLast?.[a]))[0] ?? "";
  const lastMonth = last(loans.data ?? [])?.["month"];
  const loanLast = (loans.data ?? [])
    .filter((r) => r["month"] === lastMonth)
    .map((r) => ({
      product: String(r["product"]),
      balance: n(r["balance"]),
      delinquent: n(r["delinquent"]),
      share: n(r["delinquent"]) / Math.max(n(r["balance"]), 1),
    }))
    .sort((a, b) => b.share - a.share);
  const loanBalance = loanLast.reduce((s, r) => s + r.balance, 0);
  const delinquent = loanLast.reduce((s, r) => s + r.delinquent, 0);
  const worst = loanLast[0];
  const all = threads(findings.data ?? [], ["new"], bank.window.to);
  // a thread its agent resolved is closed: it waits for nothing (CAU-2195)
  const open = all.filter((t) => t.resolution === null);
  const resolved = all.length - open.length;

  return (
    <Page
      question={`What moved in ${bank.bankName}'s book, and what needs a decision?`}
      lead="The book at a glance, what the agents found, and the events the data carries."
    >
      <Panel
        message={
          k
            ? `${f.int(k["active"])} customers with the bank at ${f.month(bank.window.to)}; ${f.pct(n(k["churned"]) / Math.max(n(k["customers"]), 1))} of the ${f.int(k["customers"])} seen over the window closed all their deposit accounts`
            : "Customers"
        }
        subject={`Customers at ${f.month(bank.window.to)} and over the window`}
        source="kpi_customers"
      >
        <QueryView data={kpi.data} loading={kpi.loading} error={kpi.error}>
          {(rows) => (
            <KpiRow columns={acquired > 0 ? 4 : 3}>
              <Kpi
                label="Customers with the bank"
                value={f.int(rows[0]?.["active"])}
                period={`At ${f.month(bank.window.to)}`}
                comparison={`${f.int(rows[0]?.["customers"])} over the window`}
              />
              <Kpi label="Business customers" value={f.int(rows[0]?.["business_customers"])} period="Over the window" />
              {acquired > 0 && <Kpi label="Came with an acquisition" value={f.int(acquired)} period="Over the window" />}
              <Kpi
                label="Closed all deposit accounts"
                value={f.int(rows[0]?.["churned"])}
                period="Over the window"
                tone="bad"
                comparison={f.pct(n(rows[0]?.["churned"]) / Math.max(n(rows[0]?.["customers"]), 1))}
              />
            </KpiRow>
          )}
        </QueryView>
      </Panel>

      <div className="grid min-w-0 grid-cols-1 gap-6 @3xl/page:grid-cols-2">
        <Panel
          message={
            depLast
              ? `Deposits ${totalLast >= totalFirst ? "grew" : "fell"} ${f.pct(Math.abs(totalLast - totalFirst) / Math.max(totalFirst, 1))} to ${f.money(totalLast, "headline")} over the window${
                  split && split.acquired > 0
                    ? `: the acquired books hold ${f.money(split.acquired, "headline")}, and legacy and new customers ${split.ownGrowth >= 0 ? "grew" : "shrank"} ${f.pct(Math.abs(split.ownGrowth))}`
                    : ""
                }`
              : "Deposits by product"
          }
          subject={`Month-end balance by product, ${bank.currency}; the largest product carries the bank's colour`}
          source="deposits_by_product_month"
        >
          <QueryView data={deposits.data} loading={deposits.loading} error={deposits.error}>
            {() => <MonthLine rows={dep.rows} keys={dep.keys} labels={dep.labels} height={240} palette={highlight(largest)} format={(v) => f.money(v)} />}
          </QueryView>
        </Panel>
        <Panel
          message={
            worst
              ? `${f.money(loanBalance, "headline")} of loans; ${f.pct(delinquent / Math.max(loanBalance, 1), 2)} past due, highest in ${labelLower(worst.product)} at ${f.pct(worst.share, 2)}`
              : "Delinquency by product"
          }
          subject={`Share of balance thirty or more days past due, by product, ${f.month(String(lastMonth ?? bank.window.to))}`}
          source="loans_by_product_month"
        >
          <QueryView data={loans.data} loading={loans.loading} error={loans.error}>
            {() => <CategoryBars rows={loanLast} x="product" keys={["share"]} palette="bad" format={(v) => f.pct(v, 2)} />}
          </QueryView>
        </Panel>
      </div>

      <Panel
        message={findings.data ? inboxLine(all, f.int, f.month(bank.window.to)) : "What the agents found"}
        subject={`The latest run on each open finding; ${open.length > 5 ? `the five most pressing of ${f.int(open.length)}` : "earlier months sit behind it"}${resolved ? "; the resolved ones on the findings page" : ""}`}
        actions={
          <Link className="text-sm underline underline-offset-4" to="/findings">
            All findings
          </Link>
        }
      >
        {findings.isPending ? (
          <Loading />
        ) : findings.error ? (
          <ErrorState message={(findings.error as Error).message} action={{ label: "Try again", onClick: () => void findings.refetch() }} />
        ) : open.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            {resolved
              ? "Every finding the agents raised has cleared; the findings page keeps them under Resolved."
              : "Run the agents from the findings page to see what moved."}
          </p>
        ) : (
          <ul className="divide-y">
            {open.slice(0, 5).map((t) => (
              <li key={t.latest.findingId} className="flex items-start gap-3 py-3">
                <SeverityBadge severity={t.severity} stale={t.stale} raised={f.month(t.latest.asOfMonth)} />
                <div className="min-w-0 space-y-1">
                  <Link to="/findings" className="block text-sm font-medium leading-snug hover:underline">
                    {t.latest.title}
                  </Link>
                  <p className="text-xs text-muted-foreground">
                    {threadNote(t, f.month)}
                    {t.earlier.length > 0 && `; raised ${t.earlier.length} ${t.earlier.length === 1 ? "time" : "times"} before`}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel askable={false} message="What happened in the book" subject="The events written into the data, in the order they started" source="story_events">
        <QueryView data={events.data} loading={events.loading} error={events.error}>
          {(rows) => (
            <ol className="grid gap-x-8 gap-y-4 @3xl/page:grid-cols-2">
              {rows.map((r) => (
                <li key={String(r["event_id"])} className="space-y-1">
                  <div className="text-sm font-medium">{String(r["event_name"])}</div>
                  <div className="text-xs text-muted-foreground">
                    {f.month(r["month_from"])}
                    {r["month_to"] && r["month_to"] !== r["month_from"] ? ` to ${f.month(r["month_to"])}` : ""}
                    {r["entity"] ? `, ${label(r["entity"])}` : ""}
                  </div>
                  <p className="max-w-prose text-sm text-muted-foreground">{String(r["description"])}</p>
                </li>
              ))}
            </ol>
          )}
        </QueryView>
      </Panel>
    </Page>
  );
}
