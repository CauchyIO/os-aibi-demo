/**
 * What the dashboard pages share that is not a component: the calls to /api/dashboards, the
 * schedule in words, moments in a time zone, and the tile layout. Pure, so Vitest covers it.
 */

import type { ScheduleInput, ScheduleView } from "@/types/dashboard-types";
import { dateLabel } from "./format";

/** A failed call, with the status and the body the server sent (a refusal carries its suggestions). */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly body: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function api<T>(method: "GET" | "POST" | "PUT" | "DELETE", url: string, profile: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: { "x-bank-profile": profile, ...(body === undefined ? {} : { "content-type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const json = (await res.json().catch(() => ({}))) as T & { error?: string };
  if (!res.ok) throw new ApiError(json.error ?? `${res.status} ${res.statusText}`, res.status, json);
  return json;
}

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function ordinal(day: number): string {
  const tens = day % 100;
  if (tens >= 11 && tens <= 13) return `${day}th`;
  return `${day}${{ 1: "st", 2: "nd", 3: "rd" }[day % 10] ?? "th"}`;
}

/** "07:30" on the locale's clock: "7:30 AM" in en-US, "07:30" elsewhere. */
export function clockTime(timeOfDay: string, locale: string): string {
  if (!locale.startsWith("en-US")) return timeOfDay;
  const [h, m] = timeOfDay.split(":").map(Number);
  const hour = (h ?? 0) % 12 === 0 ? 12 : (h ?? 0) % 12;
  return `${hour}:${String(m ?? 0).padStart(2, "0")} ${(h ?? 0) < 12 ? "AM" : "PM"}`;
}

/** "Every Monday at 07:30, Amsterdam time" (nl-NL) or "Every Monday at 7:30 AM, New York time" (en-US). */
export function scheduleSentence(
  s: Pick<ScheduleView | ScheduleInput, "frequency" | "weekday" | "dayOfMonth" | "timeOfDay" | "timezone">,
  locale: string,
): string {
  const when =
    s.frequency === "weekly" && s.weekday
      ? `Every ${WEEKDAYS[s.weekday - 1]}`
      : s.frequency === "monthly" && s.dayOfMonth
        ? `On the ${ordinal(s.dayOfMonth)} of every month`
        : "Every day";
  return `${when} at ${clockTime(s.timeOfDay, locale)}, ${zoneName(s.timezone)} time`;
}

/** A zone as a reader names it: "Europe/Amsterdam" reads "Amsterdam", "America/New_York" reads "New York". */
export function zoneName(timeZone: string): string {
  const city = timeZone.split("/").pop() ?? timeZone;
  return city.replace(/_/g, " ");
}

/**
 * A moment (ISO, UTC) as the clock in `timeZone` shows it, the date in the bank's order and the clock in
 * its convention: "Mon Oct 26, 2026, 1:30 AM" (en-US) or "Mon 26 Oct 2026, 06:30" (nl-NL).
 */
export function zonedLabel(iso: string | null | undefined, timeZone: string, locale: string): string {
  if (!iso) return "";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return iso;
  const twelve = locale.startsWith("en-US");
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone,
      weekday: "short",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "numeric",
      minute: "2-digit",
      hourCycle: twelve ? "h12" : "h23",
    })
      .formatToParts(moment)
      .map((p) => [p.type, p.value]),
  );
  const hour = twelve ? String(Number(parts["hour"])) : String(parts["hour"]).padStart(2, "0");
  const clock = `${hour}:${parts["minute"]}${twelve ? ` ${parts["dayPeriod"]}` : ""}`;
  return `${parts["weekday"]} ${dateLabel(`${parts["year"]}-${parts["month"]}-${parts["day"]}`, locale)}, ${clock}`;
}

/** A zone typed as a city or as its IANA id, back to the IANA id; null when no zone matches. */
export function resolveZone(typed: string, zones: string[]): string | null {
  const t = typed.trim().toLowerCase();
  if (!t) return null;
  return zones.find((z) => z.toLowerCase() === t) ?? zones.find((z) => zoneName(z).toLowerCase() === t) ?? null;
}

/** The reader's own time zone, for moments that are not a schedule's. */
export function browserZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

/** Who a dashboard is shared with, in a few words. */
export function sharedWords(names: string[], everyone: boolean): string {
  if (everyone) return "Everyone in this app";
  if (names.length === 0) return "Only you";
  if (names.length <= 2) return names.join(" and ");
  return `${names.slice(0, 2).join(", ")} and ${names.length - 2} more`;
}

/** Addresses typed into one box: split on commas, semicolons, spaces and new lines, trimmed and lower-cased. */
export function parseAddresses(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.split(/[\s,;]+/)) {
    const a = raw.trim().toLowerCase();
    if (a && !out.includes(a)) out.push(a);
  }
  return out;
}

export const looksLikeAddress = (a: string): boolean => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(a);

/** The grid class for a layout row: KPIs share a row as a KPI row, charts take up to two columns, a table the width. */
export function rowColumns(count: number): string {
  if (count <= 1) return "grid-cols-1";
  if (count === 2) return "grid-cols-1 @3xl/page:grid-cols-2";
  if (count === 3) return "grid-cols-1 @3xl/page:grid-cols-3";
  return "grid-cols-1 @3xl/page:grid-cols-2 @5xl/page:grid-cols-4";
}
