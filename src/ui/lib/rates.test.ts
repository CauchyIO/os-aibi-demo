import { describe, expect, it } from "vitest";
import { growthByOrigin, lastRun } from "./rates";

const series = (values: number[], from = 0) => values.map((value, i) => ({ month: `2026-${String(from + i + 1).padStart(2, "0")}`, value }));

describe("lastRun", () => {
  it("joins the moves of one direction across flat months", () => {
    // 2.00 in May, 2.25 from June, 2.50 in September
    expect(lastRun(series([2.0, 2.0, 2.0, 2.0, 2.0, 2.25, 2.25, 2.25, 2.5]))).toEqual({
      direction: 1,
      from: 2.0,
      fromMonth: "2026-05",
      to: 2.5,
      firstMove: "2026-06",
      lastMove: "2026-09",
      moves: 2,
    });
  });

  it("stops at a move the other way", () => {
    const run = lastRun(series([4.4, 3.9, 3.65, 3.65, 3.9]));
    expect(run).toMatchObject({ direction: 1, from: 3.65, to: 3.9, firstMove: "2026-05", lastMove: "2026-05", moves: 1 });
  });

  it("is null for a series that never moves", () => {
    expect(lastRun(series([1.2, 1.2, 1.2]))).toBeNull();
  });
});

describe("growthByOrigin", () => {
  it("splits the growth into the acquired books and legacy plus new", () => {
    const rows = [
      { month: "2024-10", origin: "legacy", balance: 1000 },
      { month: "2024-10", origin: "new", balance: 0 },
      { month: "2026-09", origin: "legacy", balance: 1100 },
      { month: "2026-09", origin: "new", balance: 100 },
      { month: "2026-09", origin: "acquired:Example State Bank", balance: 300 },
    ];
    expect(growthByOrigin(rows)).toEqual({ first: 1000, last: 1500, acquired: 300, ownGrowth: 0.2 });
  });

  it("is null without rows", () => {
    expect(growthByOrigin([])).toBeNull();
  });
});
