/**
 * The landing page: the question the desk answers (the mark is in the sidebar, one logo per screen), and one tile per
 * destination with the figure that page leads with. Every figure is the one the reader finds on
 * the page behind the tile, for the same month.
 */

import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { Skeleton } from "@databricks/appkit-ui/react";
import { getJson, useAnalyticsQuery } from "@/hooks/use-analytics-query";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { n } from "@/lib/format";
import { isLive, liveAt, threads } from "@/lib/findings";
import { pivot, sumBy } from "@/lib/pivot";
import type { Finding } from "@/types/api-types";

export interface Figure {
  value: string;
  label: string;
}
export type Slot = { state: "ready"; figure: Figure } | { state: "static"; text: string } | { state: "loading" } | { state: "error"; message: string };

/** A tile's figure from a query: loading, then the figure once `ready`, or the error. */
export function slotOf(q: { loading: boolean; error: string | null }, ready: boolean, figure: () => Figure): Slot {
  if (q.error) return { state: "error", message: q.error };
  if (q.loading || !ready) return { state: "loading" };
  return { state: "ready", figure: figure() };
}

/** The foot of a landing tile: the figure the page behind it leads with, or a line, a skeleton or the error. */
export function TileFigure({ slot: s }: { slot: Slot }) {
  return (
    <>
      {s.state === "ready" && (
        <>
          <span className="kpi-value num">{s.figure.value}</span>
          <span className="text-xs text-muted-foreground">{s.figure.label}</span>
        </>
      )}
      {s.state === "static" && <span className="text-xs text-muted-foreground">{s.text}</span>}
      {s.state === "loading" && (
        <span className="space-y-1.5" role="status" aria-busy="true" aria-label="Loading">
          <Skeleton className="h-6 w-24" />
          <Skeleton className="h-3 w-40" />
        </span>
      )}
      {s.state === "error" && (
        <span className="text-xs text-[var(--destructive)]" title={s.message}>
          Figure unavailable: {s.message}
        </span>
      )}
    </>
  );
}

export function HomePage() {
  const { bank, key, app } = useBank();
  const f = useFmt();
  const asOf = bank.window.to;
  const month = f.month(asOf);
  const kpi = useAnalyticsQuery("kpi_customers");
  const deposits = useAnalyticsQuery("deposits_by_product_month");
  const loans = useAnalyticsQuery("loans_by_product_month");
  const fraud = useAnalyticsQuery("fraud_cases_by_month");
  const findings = useQuery({ queryKey: ["findings", key], queryFn: () => getJson<Finding[]>("/api/agents/findings", key) });

  // the same arithmetic as the page behind each tile, anchored on the window's last month
  const depAt = pivot(deposits.data ?? [], "month", "product", "balance").rows.find((r) => r["month"] === asOf);
  const depTotal = depAt ? Object.entries(depAt).reduce((s, [k, v]) => (k === "month" ? s : s + n(v)), 0) : 0;
  const loanAt = (loans.data ?? []).filter((r) => r["month"] === asOf);
  const loanBalance = sumBy(loanAt, "balance");
  const loanDelinquent = sumBy(loanAt, "delinquent");
  const fraudAt = (fraud.data ?? []).find((r) => r["month"] === asOf);
  // only findings raised at the as-of month and not resolved by their agent count: an older one has not
  // been seen since, a resolved one has cleared (CAU-2195)
  const open = findings.data ? threads(findings.data, ["new"], asOf).filter(isLive) : null;
  const acting = open ? liveAt(open, "act") : 0;

  const slots: Record<string, Slot> = {
    "/overview": slotOf(kpi, Boolean(kpi.data?.[0]), () => ({ value: f.int(kpi.data![0]!["active"]), label: `customers with the bank at ${month}` })),
    "/deposits": slotOf(deposits, Boolean(depAt), () => ({ value: f.money(depTotal, "headline"), label: `on deposit at ${month}` })),
    "/loans": slotOf(loans, loanAt.length > 0, () => ({
      value: f.pct(loanDelinquent / Math.max(loanBalance, 1), 2),
      label: `of ${f.money(loanBalance, "headline")} of loans past due at ${month}`,
    })),
    "/fraud": slotOf(fraud, Boolean(fraud.data), () => ({
      value: f.int(fraudAt?.["cases"] ?? 0),
      label: fraudAt ? `cases in ${month}, ${f.money(fraudAt["loss"])} lost` : `cases in ${month}`,
    })),
    "/customers": { state: "static", text: `Search by name or number, for example ${bank.searchExample}` },
    "/okr": { state: "static", text: "One objective per domain, each key result judged by its own rule" },
    "/findings": findings.error
      ? { state: "error", message: (findings.error as Error).message }
      : !open
        ? { state: "loading" }
        : open.length === 0
          ? { state: "static", text: `No finding raised at ${month}. Run the agents from the findings page.` }
          : {
              state: "ready",
              figure: {
                value: f.int(open.length),
                label:
                  open.length === 1
                    ? `finding raised at ${month} waits for a decision`
                    : acting
                      ? `findings raised at ${month} wait for a decision, ${f.int(acting)} to act on`
                      : `findings raised at ${month} wait for a decision`,
              },
            },
    "/ask": { state: "static", text: "Any question about the book, answered with the SQL that ran" },
  };

  return (
    <div className="min-w-0">
      <section className="brand-band">
        <div className="mx-auto w-full max-w-6xl space-y-6 px-6 py-10 sm:py-14">
          <h1 className="max-w-[28ch] text-3xl leading-tight sm:text-4xl">{bank.headline}</h1>
          <p className="muted max-w-prose text-base">{bank.brand.tagline}</p>
          <p className="muted text-xs">Figures as of {f.month(asOf, "long")}, synthetic data</p>
        </div>
      </section>

      <div className="mx-auto w-full max-w-6xl space-y-10 px-6 py-8">
        {app.nav.map((group) => (
          <section key={group.label} className="space-y-4">
            <h2 className="text-sm font-medium text-muted-foreground">{group.label}</h2>
            <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 @3xl/page:grid-cols-3">
              {(group.tiles ?? group.items).map((item) => {
                const s = slots[item.to] ?? { state: "static" as const, text: "" };
                const Tile = item.tile;
                return (
                  <li key={item.to} className="min-w-0">
                    <Link to={item.to} className="tile h-full">
                      <item.icon className="tile-icon size-5" aria-hidden="true" />
                      <span className="text-base font-semibold leading-snug">{item.label}</span>
                      <span className="text-sm text-muted-foreground">{item.blurb}</span>
                      <span className="rule mt-auto flex min-h-14 flex-col justify-end gap-0.5 pt-3">{Tile ? <Tile /> : <TileFigure slot={s} />}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
