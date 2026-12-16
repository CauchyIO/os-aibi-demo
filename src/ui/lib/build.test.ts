import { describe, expect, it } from "vitest";
import { duration, offset, TEAM } from "./build";

describe("the build timeline's words", () => {
  it("says a duration in minutes and seconds", () => {
    expect(duration(42.4)).toBe("42 s");
    expect(duration(65)).toBe("1 min 05 s");
    expect(duration(-3)).toBe("0 s");
  });

  it("dates each line from the build's start", () => {
    expect(offset("2026-10-20T09:00:00.000Z", "2026-10-20T09:01:07.400Z")).toBe("+1:07");
    expect(offset("2026-10-20T09:00:00.000Z", "2026-10-20T08:59:59.000Z")).toBe("+0:00");
  });

  it("names the four agents in the orchestrator's order", () => {
    expect(TEAM.map((t) => t.title)).toEqual(["Interpreter", "SQL engineer", "Designer", "Reviewer"]);
  });
});
