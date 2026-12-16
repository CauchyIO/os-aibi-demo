/** A KPI: value, what it is, the period, and a comparison. Never a bare number. */

import type { ReactNode } from "react";

interface KpiProps {
  label: string;
  value: string;
  period?: string;
  comparison?: string;
  tone?: "neutral" | "good" | "bad" | "watch";
}

const toneClass: Record<NonNullable<KpiProps["tone"]>, string> = {
  neutral: "",
  good: "text-[var(--success)]",
  bad: "text-[var(--destructive)]",
  watch: "text-[var(--warning)]",
};

export function Kpi({ label, value, period, comparison, tone = "neutral" }: KpiProps) {
  // the tone colours the comparison when there is one, otherwise the value itself
  const valueTone = comparison ? "" : toneClass[tone];
  const compTone = comparison ? toneClass[tone] || "text-muted-foreground" : "";
  return (
    <div className="rule min-w-0 space-y-1 pt-3">
      <div className={`kpi-value num ${valueTone}`}>{value}</div>
      <div className="text-sm">{label}</div>
      {(period || comparison) && (
        <div className="text-xs text-muted-foreground">
          {period}
          {period && comparison ? ". " : ""}
          {comparison && <span className={compTone}>{comparison}</span>}
        </div>
      )}
    </div>
  );
}

export function KpiRow({ children, columns = 4 }: { children: ReactNode; columns?: 2 | 3 | 4 }) {
  const cols = { 2: "@3xl/page:grid-cols-2", 3: "@3xl/page:grid-cols-3", 4: "@3xl/page:grid-cols-4" }[columns];
  return <div className={`grid grid-cols-2 gap-x-8 gap-y-4 ${cols}`}>{children}</div>;
}
