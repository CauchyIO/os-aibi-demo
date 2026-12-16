// @vitest-environment jsdom
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import type { BankApp } from "@/bank";
import { useFmt } from "@/hooks/use-fmt";
import { BankProvider } from "@/hooks/use-bank";
import type { TileResult, TileView } from "@/types/dashboard-types";
import { kpiFigures } from "./dashboard-tile";

// AppKit's UI loads ECharts, which vitest's resolver cannot load; a KPI's figures need none of it
vi.mock("@databricks/appkit-ui/react", () => new Proxy({}, { get: (_, key) => (key === "then" ? undefined : () => null) }));

/** A bank of the test's own: the shared UI names no real bank. */
const APP: BankApp = {
  profile: {
    key: "demo",
    bankName: "Demo Bank",
    shortName: "Demo",
    country: "US",
    currency: "USD",
    locale: "en-US",
    headline: "",
    window: { from: "2024-10", to: "2026-09" },
    searchExample: "",
    devPort: 0,
    brand: { appName: "Book Desk", tagline: "", display: "", text: "", primary: "#000000", secondary: "#ffffff" },
  },
  sidebarOnDark: false,
  Logo: () => null,
  nav: [],
  routes: [],
};

const KPI: TileView = {
  tileId: "flow",
  title: "Average net flow a month since the cut",
  chart: "kpi",
  queryKey: null,
  queryTitle: null,
  sql: "SELECT AVG(f) AS net_flow, AVG(b) AS net_flow_before_cut FROM t",
  parameters: { month_from: "{as_of-2}" },
  x: null,
  y: [],
  series: null,
  value: "net_flow",
  columns: [],
  unit: "money",
  digits: null,
  columnUnits: {},
  maxRows: 200,
  guardNote: null,
  writtenBy: "agent",
  builtAsOf: "2026-09",
};

function result(rows: Record<string, unknown>[]): TileResult {
  return {
    tileId: "flow",
    ok: true,
    rows,
    rowCount: rows.length,
    truncated: false,
    error: null,
    errorClass: null,
    parameters: {},
    ranAt: "2026-10-20T07:00:00.000Z",
  };
}

function fmt() {
  const wrapper = ({ children }: { children: ReactNode }) => <BankProvider app={APP}>{children}</BankProvider>;
  return renderHook(() => useFmt(), { wrapper }).result.current;
}

describe("a KPI's comparison (CAU-2203)", () => {
  it("names a year-earlier column as a year earlier, with its level", () => {
    const k = kpiFigures(fmt(), { ...KPI, unit: "count", y: ["net_flow_year_earlier"] }, result([{ net_flow: 120, net_flow_year_earlier: 100 }]), "2026-09");
    expect(k?.comparison).toBe("+20 from 100 a year earlier");
  });

  it("is the column its encoding declares in y, named as written", () => {
    const k = kpiFigures(fmt(), { ...KPI, y: ["net_flow_before_cut"] }, result([{ net_flow: -1_500_000, net_flow_before_cut: -300_000 }]), "2026-09");
    expect(k?.comparison).toMatch(/^−?.*from .*300.* before the cut$/);
    expect(k?.comparison).not.toBe("A snapshot of the book");
  });

  it("says a snapshot only for one undated row with nothing declared", () => {
    expect(kpiFigures(fmt(), KPI, result([{ net_flow: -1_500_000 }]), "2026-09")?.comparison).toBe("A snapshot of the book");
    const dated = kpiFigures(fmt(), KPI, result([{ month: "2026-09", net_flow: -1_500_000 }]), "2026-09");
    expect(dated?.comparison).toBe("No earlier figure in the rows to compare with");
  });

  it("still compares a month with the month before when nothing is declared", () => {
    const k = kpiFigures(
      fmt(),
      { ...KPI, unit: "count" },
      result([
        { month: "2026-08", net_flow: 10 },
        { month: "2026-09", net_flow: 12 },
      ]),
      "2026-09",
    );
    expect(k?.comparison).toMatch(/from Aug 2026$/);
  });
});
