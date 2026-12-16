import { describe, expect, it } from "vitest";
import type { Finding, FindingResolution } from "@/types/api-types";
import { inboxLine, isLive, liveAt, threadNote, threads } from "./findings";

const finding = (over: Partial<Finding>): Finding => ({
  findingId: over.findingId ?? `${over.agentKey ?? "a"}-${over.asOfMonth ?? ""}`,
  profile: "demo",
  agentKey: "maturity_wall_watch",
  agentName: "Maturity wall watch",
  severity: "watch",
  title: "t",
  explanation: "",
  proposal: "",
  evidence: [],
  rows: [],
  queryKeys: [],
  detectedAt: "2026-10-20T00:00:00Z",
  asOfMonth: "2026-09",
  status: "new",
  reportPath: null,
  authoredBy: "rules",
  threadKey: "office",
  resolution: null,
  ...over,
});
const resolution = (asOfMonth: string): FindingResolution => ({
  sinceMonth: asOfMonth,
  asOfMonth,
  figure: { label: "Balloon principal due Aug 2026 to Jan 2027", value: "$12.6M" },
  evidence: [],
  sentence: "$12.6M of office balloons fall due in Aug 2026 to Jan 2027, below the $20M the watch calls a wall",
  resolvedAt: "2026-10-20T00:00:00Z",
});
const month = (m: string) => ({ "2026-04": "Apr 2026", "2026-06": "Jun 2026", "2026-07": "Jul 2026", "2026-09": "Sep 2026" })[m] ?? m;

describe("threads", () => {
  it("badges a thread with its latest severity and says the earlier, higher one as text", () => {
    const [t] = threads(
      [finding({ asOfMonth: "2026-09", severity: "watch", findingId: "b" }), finding({ asOfMonth: "2026-06", severity: "act", findingId: "a" })],
      ["new"],
      "2026-09",
    );
    expect(t?.severity).toBe("watch");
    expect(t?.peak).toEqual({ severity: "act", asOfMonth: "2026-06" });
    expect(t?.stale).toBe(false);
    expect(threadNote(t!, month)).toBe("Maturity wall watch, as of Sep 2026; Watch (Act in Jun 2026)");
  });

  it("marks a thread not raised at the window end as stale, keeps it out of the counts and sorts it last", () => {
    const list = threads(
      [
        finding({ agentKey: "maturity_wall_watch", asOfMonth: "2026-04", severity: "act", findingId: "old" }),
        finding({ agentKey: "fraud_wave_watch", agentName: "Fraud wave watch", asOfMonth: "2026-09", severity: "watch", findingId: "new" }),
      ],
      ["new"],
      "2026-09",
    );
    expect(list.map((t) => t.latest.findingId)).toEqual(["new", "old"]);
    expect(list[1]?.stale).toBe(true);
    expect(liveAt(list, "act")).toBe(0);
    expect(liveAt(list, "watch")).toBe(1);
    expect(threadNote(list[1]!, month)).toBe("Raised Apr 2026; not seen since (Maturity wall watch)");
  });

  it("without an as-of month nothing is stale", () => {
    expect(threads([finding({ asOfMonth: "2026-04" })]).every((t) => !t.stale)).toBe(true);
  });

  it("closes a thread its agent resolved: out of the counts, neither live nor stale, sorted last", () => {
    const list = threads(
      [
        finding({ asOfMonth: "2026-04", severity: "act", findingId: "wall", resolution: resolution("2026-07") }),
        finding({ agentKey: "fraud_wave_watch", agentName: "Fraud wave watch", asOfMonth: "2026-04", severity: "watch", findingId: "old" }),
        finding({ agentKey: "acquired_book_watch", agentName: "Acquired book watch", asOfMonth: "2026-09", severity: "act", findingId: "live" }),
      ],
      ["new"],
      "2026-09",
    );
    expect(list.map((t) => t.latest.findingId)).toEqual(["live", "old", "wall"]);
    const wall = list[2]!;
    expect(wall.resolution?.asOfMonth).toBe("2026-07");
    expect(wall.stale).toBe(false);
    expect(isLive(wall)).toBe(false);
    expect(liveAt(list, "act")).toBe(1);
    expect(threadNote(wall, month)).toBe("Raised Apr 2026 as Act; resolved Jul 2026 (Maturity wall watch)");
  });

  it("reopens a thread when its agent raises the subject again after the resolution", () => {
    const [t] = threads(
      [
        finding({ asOfMonth: "2026-04", findingId: "a", resolution: resolution("2026-07") }),
        finding({ asOfMonth: "2026-09", findingId: "b", severity: "act" }),
      ],
      ["new"],
      "2026-09",
    );
    expect(t?.latest.findingId).toBe("b");
    expect(t?.resolution).toBeNull();
    expect(isLive(t!)).toBe(true);
  });

  it("words one inbox headline for the findings page and the overview (the overview adds the month): live, stale and resolved apart", () => {
    const list = threads(
      [
        finding({ asOfMonth: "2026-04", severity: "act", findingId: "wall", resolution: resolution("2026-07") }),
        finding({ agentKey: "fraud_wave_watch", agentName: "Fraud wave watch", asOfMonth: "2026-04", severity: "act", findingId: "old" }),
        finding({ agentKey: "acquired_book_watch", agentName: "Acquired book watch", asOfMonth: "2026-09", severity: "act", findingId: "live" }),
      ],
      ["new"],
      "2026-09",
    );
    const n = (v: number) => String(v);
    expect(inboxLine(list, n, "Sep 2026")).toBe("1 finding waits for a decision at Sep 2026; 1 not seen since an earlier month; 1 resolved by its agent");
    expect(inboxLine(list.slice(1, 2), n)).toBe("No finding waits for a decision; 1 not seen since an earlier month");
    expect(inboxLine([], n)).toBe("No open findings");
  });
});
