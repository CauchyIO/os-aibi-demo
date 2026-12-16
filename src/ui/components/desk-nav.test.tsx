// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { Circle, LayoutDashboard, Square } from "lucide-react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { SidebarProvider } from "@databricks/appkit-ui/react";
import { deskNav, type NavGroup, type NavItem } from "@/nav";
import { DeskCrumbs, DeskNav } from "./desk-nav";

// a navigation of the test's own, built as a bank builds its own: the shared UI names no bank
const page = (to: string, label: string, icon = Circle): NavItem => ({ to, label, icon, blurb: "" });
const OVERVIEW = page("/overview", "Overview");
const DEPOSITS = page("/deposits", "Deposits", Square);
const LENDING = page("/lending", "Lending");
const NAV: NavGroup[] = [
  ...deskNav([OVERVIEW, DEPOSITS, LENDING], [DEPOSITS, LENDING]),
  { label: "Mine", items: [page("/dashboards", "My dashboards", LayoutDashboard), page("/new-dashboard", "New dashboard")] },
];
// the folding sections and the always-open ones, with an entry of each of the latter
const FOLDING = ["The book", "Objectives"];
const ALWAYS: [string, string][] = [
  ["Agents", "Findings"],
  ["Mine", "My dashboards"],
];

beforeAll(() => {
  // AppKit's sidebar asks whether the screen is a phone; jsdom has no media queries
  Object.defineProperty(window, "matchMedia", {
    value: (query: string) => ({ matches: false, media: query, onchange: null, addEventListener: () => {}, removeEventListener: () => {} }),
  });
});
afterEach(cleanup);

function shell(path: string) {
  const router = createMemoryRouter(
    [
      {
        path: "*",
        element: (
          <SidebarProvider>
            <div data-testid="sidebar">
              <DeskNav nav={NAV} />
            </div>
            <DeskCrumbs nav={NAV} bankName="Test Bank" />
          </SidebarProvider>
        ),
      },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

const sidebar = () => screen.getByTestId("sidebar");
const trigger = (section: string) => screen.getByRole("button", { name: section });
/** The folding sections whose trigger says it is expanded; each of the two must say true or false. */
function expanded(): string[] {
  for (const s of FOLDING) expect(["true", "false"]).toContain(trigger(s).getAttribute("aria-expanded"));
  return FOLDING.filter((s) => trigger(s).getAttribute("aria-expanded") === "true");
}
/** Agents and Mine: their entries shown, their header a plain label, no button and no `aria-expanded`; every header a heading. */
function alwaysOpen() {
  const headings = within(sidebar()).getAllByRole("heading", { level: 3 });
  expect(headings.map((h) => h.textContent)).toEqual([...FOLDING, ...ALWAYS.map(([section]) => section)]);
  for (const [section, entry] of ALWAYS) {
    expect(within(sidebar()).getByRole("link", { name: entry })).toBeTruthy();
    expect(screen.queryByRole("button", { name: section })).toBeNull();
    const label = screen.getByText(section, { selector: '[data-sidebar="group-label"]' });
    expect(label.hasAttribute("aria-expanded")).toBe(false);
  }
}

describe("DeskNav", () => {
  it.each([
    ["/", "The book"],
    ["/deposits", "The book"],
    ["/okr/deposits", "Objectives"],
    ["/findings", "The book"],
    ["/ask", "The book"],
    ["/dashboards/x", "The book"],
  ])("on %s opens %s of the two folding sections and keeps Agents and Mine open", (path, section) => {
    shell(path);
    expect(expanded()).toEqual([section]);
    alwaysOpen();
  });

  it("keeps Objectives open on /findings after /okr/deposits, and on the other routes outside the two", async () => {
    const router = shell("/okr/deposits");
    for (const path of ["/findings", "/ask", "/dashboards/x", "/"]) {
      await act(() => router.navigate(path));
      expect(expanded()).toEqual(["Objectives"]);
      alwaysOpen();
    }
  });

  it("marks the longest entry active: Deposits under Objectives on /okr/deposits, not the Overview", () => {
    shell("/okr/deposits");
    const current = document.querySelectorAll('[aria-current="page"]');
    expect([...current].map((a) => [a.getAttribute("href"), a.textContent])).toEqual([
      ["/okr/deposits", "Deposits"],
      [null, "Deposits"], // the breadcrumb's page
    ]);
  });

  it("marks the active entry in an always-open section", () => {
    shell("/dashboards/x");
    expect(within(sidebar()).getByRole("link", { name: "My dashboards" }).getAttribute("aria-current")).toBe("page");
  });

  it("opens the closed folding section by its header and folds the other; the open header keeps it open", () => {
    shell("/deposits");
    fireEvent.click(trigger("Objectives"));
    expect(expanded()).toEqual(["Objectives"]);
    expect(screen.getByRole("link", { name: "Lending" }).getAttribute("href")).toBe("/okr/lending");
    fireEvent.click(trigger("The book"));
    expect(expanded()).toEqual(["The book"]);
    // the open section's header does not fold it: one of the two stays open
    fireEvent.click(trigger("The book"));
    expect(expanded()).toEqual(["The book"]);
    alwaysOpen();
  });

  it("opens the route's folding section on a route into either, and keeps the one opened by hand outside them", async () => {
    const router = shell("/deposits");
    await act(() => router.navigate("/okr/lending"));
    expect(expanded()).toEqual(["Objectives"]);
    await act(() => router.navigate("/okr"));
    expect(expanded()).toEqual(["Objectives"]);
    await act(() => router.navigate("/lending"));
    expect(expanded()).toEqual(["The book"]);
    // opened by hand, then a route outside the two: it stays; a route into the book gives way to the book
    fireEvent.click(trigger("Objectives"));
    await act(() => router.navigate("/findings"));
    expect(expanded()).toEqual(["Objectives"]);
    await act(() => router.navigate("/deposits"));
    expect(expanded()).toEqual(["The book"]);
  });

  it("moves between the two folding headers with the arrow keys, never onto Agents or Mine", () => {
    shell("/");
    trigger("The book").focus();
    fireEvent.keyDown(trigger("The book"), { key: "ArrowDown" });
    expect(document.activeElement).toBe(trigger("Objectives"));
    fireEvent.keyDown(trigger("Objectives"), { key: "ArrowDown" });
    expect(document.activeElement).toBe(trigger("The book"));
    fireEvent.keyDown(trigger("The book"), { key: "ArrowUp" });
    expect(document.activeElement).toBe(trigger("Objectives"));
  });
});

describe("DeskCrumbs", () => {
  const nav = () => screen.getByRole("navigation", { name: "breadcrumb" });
  const crumbs = () => nav().textContent;

  it("reads section › entry with the longest entry", () => {
    shell("/okr/deposits");
    expect(crumbs()).toBe("Test Bank›Objectives›Deposits");
  });

  it("names the book's section on a book page and links the entry from a deeper route", () => {
    shell("/deposits");
    expect(crumbs()).toBe("Test Bank›The book›Deposits");
    cleanup();
    shell("/dashboards/x");
    expect(crumbs()).toBe("Test Bank›Mine›My dashboards");
    expect(within(nav()).getByRole("link", { name: "My dashboards" }).getAttribute("href")).toBe("/dashboards");
  });

  it("shows nothing on the landing page", () => {
    shell("/");
    expect(screen.queryByRole("navigation", { name: "breadcrumb" })).toBeNull();
  });
});
