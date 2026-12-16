/** The words of the dashboard team's timeline (CAU-2184): the agents in order, durations, line offsets. Pure, so Vitest covers it. */

export const TEAM = [
  { agent: "interpreter", title: "Interpreter", job: "reads the question" },
  { agent: "sql_engineer", title: "SQL engineer", job: "writes the queries" },
  { agent: "designer", title: "Designer", job: "lays out the tiles" },
  { agent: "reviewer", title: "Reviewer", job: "checks the work" },
] as const;

/** "1 min 05 s", "42 s". */
export function duration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
}

/** The offset of a line from the build's start, "+0:42". */
export function offset(startedAt: string, at: string): string {
  const s = Math.max(0, Math.round((Date.parse(at) - Date.parse(startedAt)) / 1000));
  return `+${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
