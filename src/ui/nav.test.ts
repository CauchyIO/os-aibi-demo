import { Circle, Square, Triangle } from "lucide-react";
import { describe, expect, it } from "vitest";
import { deskNav, matchNav, type NavGroup, type NavItem, openSection, sidebarLayout } from "./nav";

// a book of the test's own: the shared UI names no bank
const page = (to: string, label: string, icon = Circle): NavItem => ({ to, label, icon, blurb: "" });
const START = page("/start", "Start");
const SAVINGS = page("/savings", "Savings", Square);
const LENDING = page("/lending", "Lending", Triangle);
const PEOPLE = page("/people", "People");

describe("deskNav", () => {
  it("gives Objectives an Overview, then the objectives' book pages in the book's order with their label and icon", () => {
    const objectives = deskNav([START, SAVINGS, LENDING, PEOPLE], [PEOPLE, SAVINGS])[1];
    expect(objectives?.label).toBe("Objectives");
    expect(objectives?.items.map((i) => [i.to, i.label, i.icon])).toEqual([
      ["/okr", "Overview", objectives?.items[0]?.icon],
      ["/okr/savings", "Savings", Square],
      ["/okr/people", "People", Circle],
    ]);
  });

  it("gives a book page without an objective no Objectives entry", () => {
    const objectives = deskNav([START, SAVINGS, LENDING], [SAVINGS])[1];
    expect(objectives?.items.map((i) => i.to)).toEqual(["/okr", "/okr/savings"]);
  });

  it("refuses an objective that is not a book page", () => {
    expect(() => deskNav([START, SAVINGS], [LENDING])).toThrow("Objectives without a book page: /lending");
  });

  it("folds the book and the objectives only, side by side at the top", () => {
    expect(deskNav([START, SAVINGS], [SAVINGS]).map((g) => [g.label, g.folds ?? false])).toEqual([
      ["The book", true],
      ["Objectives", true],
      ["Agents", false],
    ]);
  });

  it("keeps one landing tile for the objectives", () => {
    const objectives = deskNav([START, SAVINGS, LENDING], [SAVINGS, LENDING])[1];
    expect(objectives?.tiles?.map((i) => [i.to, i.label])).toEqual([["/okr", "Objectives and key results"]]);
  });
});

describe("matchNav and openSection", () => {
  const nav = deskNav([START, SAVINGS, LENDING], [SAVINGS]);

  it("takes the longest entry, so an objective's page is not its Overview", () => {
    expect(matchNav(nav, "/okr/savings")?.item.label).toBe("Savings");
    expect(matchNav(nav, "/okr/savings")?.group.label).toBe("Objectives");
    expect(matchNav(nav, "/okr")?.item.label).toBe("Overview");
    expect(matchNav(nav, "/savings")?.group.label).toBe("The book");
  });

  it("matches whole path segments only", () => {
    expect(matchNav(nav, "/savings/123")?.item.to).toBe("/savings");
    expect(matchNav(nav, "/savingsplan")).toBeNull();
  });

  it("opens the folding group holding the route", () => {
    expect(openSection(nav, "/okr/savings")).toBe("Objectives");
    expect(openSection(nav, "/savings", "Objectives")).toBe("The book");
  });

  it("keeps the one open before on a route outside the folding groups, the book on first load", () => {
    expect(openSection(nav, "/")).toBe("The book");
    expect(openSection(nav, "/nowhere")).toBe("The book");
    expect(openSection(nav, "/findings")).toBe("The book");
    expect(openSection(nav, "/findings", "Objectives")).toBe("Objectives");
    expect(openSection(nav, "/", "Objectives")).toBe("Objectives");
    // a group that does not fold is never the open section
    expect(openSection(nav, "/findings", "Agents")).toBe("The book");
  });
});

describe("sidebarLayout", () => {
  const group = (label: string, folds = false): NavGroup => ({ label, items: [], folds });
  const labels = (gs: NavGroup[]) => gs.map((g) => g.label);

  it("keeps the order: the groups before the folding ones, the folding ones, the groups after", () => {
    const layout = sidebarLayout([group("Start"), group("A", true), group("B", true), group("Agents"), group("Mine")]);
    expect([labels(layout.before), labels(layout.folding), labels(layout.after)]).toEqual([["Start"], ["A", "B"], ["Agents", "Mine"]]);
  });

  it("puts every group in the open ones when none folds", () => {
    expect(labels(sidebarLayout([group("Agents"), group("Mine")]).before)).toEqual(["Agents", "Mine"]);
  });

  it("refuses a folding group apart from the others rather than moving it", () => {
    expect(() => sidebarLayout([group("A", true), group("Agents"), group("B", true)])).toThrow("Folding groups apart from the others: B");
  });
});
