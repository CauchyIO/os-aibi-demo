import { describe, expect, it } from "vitest";
import { clockTime, looksLikeAddress, parseAddresses, resolveZone, rowColumns, scheduleSentence, sharedWords, zonedLabel, zoneName } from "./dashboards";

describe("the schedule in words", () => {
  it("names the day, the time and the zone", () => {
    expect(scheduleSentence({ frequency: "weekly", weekday: 1, dayOfMonth: null, timeOfDay: "07:30", timezone: "Europe/Amsterdam" }, "nl-NL")).toBe(
      "Every Monday at 07:30, Amsterdam time",
    );
    expect(scheduleSentence({ frequency: "monthly", weekday: null, dayOfMonth: 22, timeOfDay: "06:00", timezone: "America/New_York" }, "nl-NL")).toBe(
      "On the 22nd of every month at 06:00, New York time",
    );
    expect(scheduleSentence({ frequency: "daily", weekday: null, dayOfMonth: null, timeOfDay: "18:05", timezone: "UTC" }, "nl-NL")).toBe(
      "Every day at 18:05, UTC time",
    );
    expect(scheduleSentence({ frequency: "monthly", weekday: null, dayOfMonth: 11, timeOfDay: "06:00", timezone: "UTC" }, "nl-NL")).toContain("11th");
    expect(scheduleSentence({ frequency: "weekly", weekday: 1, dayOfMonth: null, timeOfDay: "07:30", timezone: "America/New_York" }, "en-US")).toBe(
      "Every Monday at 7:30 AM, New York time",
    );
    expect(clockTime("00:05", "en-US")).toBe("12:05 AM");
    expect(clockTime("18:05", "en-US")).toBe("6:05 PM");
    expect(clockTime("18:05", "nl-NL")).toBe("18:05");
  });
  it("reads a zone typed as a city back to its IANA id", () => {
    const zones = ["America/New_York", "Europe/Amsterdam"];
    expect(resolveZone("new york", zones)).toBe("America/New_York");
    expect(resolveZone("Europe/Amsterdam", zones)).toBe("Europe/Amsterdam");
    expect(resolveZone("Atlantis", zones)).toBeNull();
  });
});

describe("a moment on the schedule's clock", () => {
  it("shows the UTC moment in the zone, the date in the bank's order", () => {
    // 05:30 UTC on Monday 26 October 2026 is 06:30 in Amsterdam (winter time from 25 October)
    expect(zonedLabel("2026-10-26T05:30:00.000Z", "Europe/Amsterdam", "nl-NL")).toBe("Mon 26 Oct 2026, 06:30");
    expect(zonedLabel("2026-10-26T05:30:00.000Z", "America/New_York", "en-US")).toBe("Mon Oct 26, 2026, 1:30 AM");
    expect(zonedLabel("2026-10-26T18:05:00.000Z", "America/New_York", "en-US")).toBe("Mon Oct 26, 2026, 2:05 PM");
    expect(zonedLabel(null, "UTC", "en-US")).toBe("");
    expect(zoneName("America/New_York")).toBe("New York");
  });
});

describe("who it is shared with", () => {
  it("says it in a few words", () => {
    expect(sharedWords([], false)).toBe("Only you");
    expect(sharedWords(["Ann Lee"], true)).toBe("Everyone in this app");
    expect(sharedWords(["Ann Lee", "Bob"], false)).toBe("Ann Lee and Bob");
    expect(sharedWords(["A", "B", "C", "D"], false)).toBe("A, B and 2 more");
  });
  it("reads addresses from one box", () => {
    expect(parseAddresses(" Ann@Bank.example,bob@bank.example\nann@bank.example ;  ")).toEqual(["ann@bank.example", "bob@bank.example"]);
    expect(looksLikeAddress("ann@bank.example")).toBe(true);
    expect(looksLikeAddress("ann")).toBe(false);
  });
});

describe("the layout", () => {
  it("never puts more than two charts abreast below the widest screens", () => {
    expect(rowColumns(1)).toBe("grid-cols-1");
    expect(rowColumns(2)).toContain("@3xl/page:grid-cols-2");
    expect(rowColumns(4)).toContain("@3xl/page:grid-cols-2");
  });
});
