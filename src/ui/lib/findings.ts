import type { Finding, FindingResolution } from "@/types/api-types";

export interface FindingThread {
  latest: Finding;
  /** Earlier runs on the same subject, newest first. */
  earlier: Finding[];
  /** The latest finding's severity: what the agent says about the subject now. */
  severity: Finding["severity"];
  /** An earlier run rated the subject higher than the latest does: that severity and its month, said as text. */
  peak: { severity: Finding["severity"]; asOfMonth: string } | null;
  /**
   * The agent's resolution after the latest finding: a later run saw the condition cleared, so the
   * thread is closed (CAU-2195). A later finding on the subject reopens it.
   */
  resolution: FindingResolution | null;
  /**
   * The latest finding is older than the month the desk is as of and no resolution came after it: the
   * condition has not been seen since, because its agent did not run at that month (the fallback).
   */
  stale: boolean;
}

const RANK = { act: 0, watch: 1, info: 2 } as const;

/**
 * One row per subject: an agent's finding about one product or cohort, with the earlier as-of
 * months behind it. A watch that fires every quarter is one thread with a history, not three
 * alarms; two different subjects from one agent in one month are two rows, never one. `asOf` is the
 * bank's window end: a thread whose latest finding is older is stale and sorts after the live ones,
 * unless its agent resolved it, which sorts it last.
 */
export function threads(findings: Finding[], statuses: Finding["status"][] = ["new"], asOf?: string): FindingThread[] {
  const bySubject = new Map<string, Finding[]>();
  for (const f of findings) {
    if (!statuses.includes(f.status)) continue;
    const key = `${f.agentKey}|${f.threadKey}`;
    const list = bySubject.get(key) ?? [];
    list.push(f);
    bySubject.set(key, list);
  }
  const out: FindingThread[] = [];
  for (const list of bySubject.values()) {
    list.sort((a, b) => (b.asOfMonth ?? "").localeCompare(a.asOfMonth ?? "") || b.detectedAt.localeCompare(a.detectedAt));
    // findings that share the latest as-of month are different subjects the agent did not key apart: keep each its own row
    const latestMonth = list[0]!.asOfMonth;
    const heads = list.filter((f) => f.asOfMonth === latestMonth);
    const tail = list.filter((f) => f.asOfMonth !== latestMonth);
    // the latest resolution any run of the subject recorded, if it came after the latest finding
    const resolution =
      list
        .map((f) => f.resolution)
        .filter((r): r is FindingResolution => r != null && r.asOfMonth > (latestMonth ?? ""))
        .sort((a, b) => b.asOfMonth.localeCompare(a.asOfMonth))[0] ?? null;
    heads.forEach((head, i) => {
      const earlier = i === 0 ? tail : [];
      const higher = earlier.filter((e) => RANK[e.severity] < RANK[head.severity]).sort((a, b) => RANK[a.severity] - RANK[b.severity])[0];
      out.push({
        latest: head,
        earlier,
        severity: head.severity,
        peak: higher ? { severity: higher.severity, asOfMonth: higher.asOfMonth ?? "" } : null,
        resolution,
        stale: resolution === null && asOf !== undefined && (head.asOfMonth ?? "") < asOf,
      });
    });
  }
  const order = (t: FindingThread) => (t.resolution ? 2 : t.stale ? 1 : 0);
  return out.sort(
    (a, b) =>
      order(a) - order(b) ||
      (a.resolution && b.resolution ? b.resolution.asOfMonth.localeCompare(a.resolution.asOfMonth) : 0) ||
      RANK[a.severity] - RANK[b.severity] ||
      (b.latest.asOfMonth ?? "").localeCompare(a.latest.asOfMonth ?? ""),
  );
}

/** A thread the agent raised at the as-of month and has not resolved: what needs a decision. */
export function isLive(t: FindingThread): boolean {
  return !t.stale && t.resolution === null;
}

/** Live threads at a severity: what the "Act now" and "Watch" counts and the landing tile count. */
export function liveAt(list: FindingThread[], severity: Finding["severity"]): number {
  return list.filter((t) => isLive(t) && t.severity === severity).length;
}

const WORD: Record<Finding["severity"], string> = { act: "Act", watch: "Watch", info: "Note" };

/**
 * The line under a thread's title: who raised it and when, "Raised Apr 2026; not seen since" for a
 * stale thread, "Raised Jan 2026 as Act; resolved Jun 2026" for a resolved one, and an earlier higher severity
 * as text ("Watch (Act in Jun 2026)"). `month` formats "2026-06".
 */
export function threadNote(t: FindingThread, month: (m: string) => string): string {
  if (t.resolution)
    return `Raised ${month(t.latest.asOfMonth ?? "")} as ${WORD[t.severity]}; resolved ${month(t.resolution.sinceMonth)} (${t.latest.agentName})`;
  const peak = t.peak ? `; ${WORD[t.severity]} (${WORD[t.peak.severity]} in ${month(t.peak.asOfMonth)})` : "";
  if (t.stale) return `Raised ${month(t.latest.asOfMonth ?? "")}; not seen since (${t.latest.agentName})${peak}`;
  return `${t.latest.agentName}, as of ${month(t.latest.asOfMonth ?? "")}${peak}`;
}

/**
 * The inbox's headline, one sentence for the findings page and the overview so the two agree: what waits
 * for a decision (live threads), what has not been seen since an earlier month (stale) and what the agents
 * resolved. `n` formats a count, `at` the month the desk is as of.
 */
export function inboxLine(list: FindingThread[], n: (v: number) => string, at?: string): string {
  if (list.length === 0) return "No open findings";
  const live = list.filter(isLive).length;
  const stale = list.filter((t) => t.stale).length;
  const resolved = list.filter((t) => t.resolution !== null).length;
  const when = at ? ` at ${at}` : "";
  const head = live ? `${n(live)} ${live === 1 ? "finding waits" : "findings wait"} for a decision${when}` : `No finding waits for a decision${when}`;
  return (
    head +
    (stale ? `; ${n(stale)} not seen since an earlier month` : "") +
    (resolved ? `; ${n(resolved)} resolved by ${resolved === 1 ? "its agent" : "their agents"}` : "")
  );
}
