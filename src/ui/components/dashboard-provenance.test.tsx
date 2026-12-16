// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { BankApp } from "@/bank";
import { BankProvider } from "@/hooks/use-bank";
import type { TileResult, TileView } from "@/types/dashboard-types";
import { originScope, TileProvenance } from "./dashboard-provenance";

/** A bank of the test's own: the shared UI names no real bank. */
const APP: BankApp = {
  profile: {
    key: "demo",
    bankName: "Demo Bank",
    shortName: "Demo",
    country: "NL",
    currency: "EUR",
    locale: "nl-NL",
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

const TILE: TileView = {
  tileId: "net_flow",
  title: "Savings left at 0.6 million a month",
  chart: "month_bars",
  queryKey: "monthly_flow",
  queryTitle: null,
  sql: "SELECT month, net_flow FROM flows",
  parameters: { month: "{as_of}" },
  x: "month",
  y: ["net_flow"],
  series: null,
  value: null,
  columns: [],
  unit: "money",
  digits: null,
  columnUnits: {},
  maxRows: 200,
  guardNote: "The model's title named 4.2% where the data holds 3.9%; the title was rewritten.",
  writtenBy: "agent",
  builtAsOf: "2026-09",
};

const RESULT: TileResult = {
  tileId: "net_flow",
  ok: true,
  rows: [],
  rowCount: 0,
  truncated: false,
  error: null,
  errorClass: null,
  parameters: { month: "2026-09" },
  ranAt: "2026-10-20T07:00:00.000Z",
};

afterEach(cleanup);

describe("a tile's provenance", () => {
  it("shows the number guard's note when the guard rewrote the title, the data month, the query and its SQL", () => {
    render(
      <BankProvider app={APP}>
        <TileProvenance tile={TILE} result={RESULT} asOf="2026-09" />
      </BankProvider>,
    );
    expect(screen.getByRole("note").textContent).toBe(`The number guard rewrote this title: ${TILE.guardNote}`);
    expect(screen.getByText(/Sep 2026 data, saved query “Monthly flow”/)).toBeTruthy();
    expect(screen.getByText("SELECT month, net_flow FROM flows")).toBeTruthy();
    expect(screen.getByText(/with month Sep 2026/)).toBeTruthy();
  });

  it("says nothing about the guard when it rewrote nothing", () => {
    render(
      <BankProvider app={APP}>
        <TileProvenance tile={{ ...TILE, guardNote: null }} result={RESULT} asOf="2026-09" />
      </BankProvider>,
    );
    expect(screen.queryByRole("note")).toBeNull();
  });
});

describe("a tile's scope by origin (CAU-2203)", () => {
  it("says which book a whole-result origin filter keeps, and nothing for a split inside a CASE", () => {
    expect(originScope("SELECT SUM(b) FROM v WHERE product='cd' AND origin IN ('legacy','new') GROUP BY 1")).toBe(
      "Only the legacy and new book: the acquired banks are left out",
    );
    expect(originScope("SELECT x FROM v WHERE v.origin NOT LIKE 'acquired:%'")).toBe("The acquired banks are left out");
    expect(originScope("SELECT SUM(CASE WHEN origin IN ('legacy','new') THEN b END) AS b FROM v")).toBeNull();
    expect(originScope("SELECT month, SUM(b) FROM v GROUP BY month")).toBeNull();
  });
});
