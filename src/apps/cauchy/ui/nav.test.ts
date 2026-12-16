import { describe, expect, it } from "vitest";
import { OVERVIEW } from "@/nav";
import { objectivesFromOkr } from "@/testing/objectives";
import { BANK } from "./bank";

// the bank's Objectives menu is what its okr.yaml says: Overview, then one entry per domain's page (CAU-2212)
describe("the Objectives menu", () => {
  const objectives = BANK.nav.find((g) => g.label === "Objectives")?.items ?? [];

  it("is Overview, then one entry per page: of okr.yaml, in the book's order, with the book's label and icon", () => {
    const expected = objectivesFromOkr(BANK.nav, new URL("../okr.yaml", import.meta.url));
    expect(objectives.length).toBeGreaterThan(1);
    expect(objectives).toMatchObject(expected);
  });

  it("gives the book's Overview no entry", () => {
    expect(objectives.map((i) => i.to)).not.toContain(`/okr${OVERVIEW.to}`);
    expect(objectives.filter((i) => i.label === OVERVIEW.label).map((i) => i.to)).toEqual(["/okr"]);
  });
});
