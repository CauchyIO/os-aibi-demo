// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { BankApp } from "@/bank";
import { BankProvider } from "@/hooks/use-bank";
import { RowsTable } from "./rows-table";

// the kit's parts as plain elements (the chart engine cannot load here)
vi.mock("@databricks/appkit-ui/react", async () => {
  const { createElement } = await import("react");
  const part =
    (tag: string) =>
    ({ children, onClick, disabled }: { children?: unknown; onClick?: () => void; disabled?: boolean }) =>
      createElement(tag, { onClick, disabled }, children as never);
  const tags: Record<string, string> = {
    Button: "button",
    Table: "table",
    TableHeader: "thead",
    TableBody: "tbody",
    TableRow: "tr",
    TableHead: "th",
    TableCell: "td",
  };
  const names = [
    "Alert",
    "AlertDescription",
    "AlertTitle",
    "Badge",
    "Card",
    "CardContent",
    "CardHeader",
    "Empty",
    "EmptyDescription",
    "EmptyHeader",
    "EmptyTitle",
    "Skeleton",
  ];
  return Object.fromEntries([...names, ...Object.keys(tags)].map((n) => [n, part(tags[n] ?? "div")]));
});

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

const ROWS = [
  { customer_id: "C-1", last_name: "Merkx", outstanding: 1000 },
  { customer_id: "C-2", last_name: "Saxo", outstanding: 2000 },
];

/** A column `room` px wide and a table that needs `need` px, as the browser would measure them. */
function widths(room: number, need: number) {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(room);
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockReturnValue(need);
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private readonly cb: () => void) {}
      observe() {
        this.cb();
      }
      disconnect() {}
    },
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("RowsTable in a column narrower than the table (CAU-2213)", () => {
  it("keeps the table where it fits", async () => {
    widths(800, 600);
    await act(async () => {
      render(
        <BankProvider app={APP}>
          <RowsTable rows={ROWS} />
        </BankProvider>,
      );
    });
    expect(screen.getAllByRole("table").length).toBe(1);
  });

  it("becomes a list, rows still clickable, where it would scroll sideways", async () => {
    widths(400, 900);
    const open = vi.fn();
    await act(async () => {
      render(
        <BankProvider app={APP}>
          <RowsTable rows={ROWS} onRowClick={open} />
        </BankProvider>,
      );
    });
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("C-2")).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button")[1] as HTMLElement);
    expect(open).toHaveBeenCalledWith(ROWS[1]);
  });
});
