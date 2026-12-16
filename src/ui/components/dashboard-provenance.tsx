/**
 * Where a dashboard tile's figures come from (CAU-2163), apart from the tile so it carries no chart: the
 * data month, the saved query by name, its id, parameters and SQL behind a disclosure, and the number
 * guard's note when the guard rewrote the tile's title.
 */

import { type Fmt, useFmt } from "@/hooks/use-fmt";
import { label, labelLower } from "@/lib/format";
import type { TileResult, TileView } from "@/types/dashboard-types";

/** A parameter's value as a reader says it: a month as "Sep 2026", anything else as it is. */
function paramWords(f: Fmt, v: unknown): string {
  return typeof v === "string" && /^\d{4}-\d{2}$/.test(v) ? f.month(v) : String(v);
}

/**
 * The part of the book a tile's SQL keeps when it filters on `origin` for the whole result (not inside a CASE), so
 * a tile that leaves out the acquired banks says so on the page (CAU-2203, round 2 of the critics: "$104M" of CDs
 * read as the whole book while $30M of acquired CDs were filtered out).
 */
export function originScope(sql: string | null): string | null {
  if (!sql) return null;
  const quoted = (list: string) => [...list.matchAll(/'([^']*)'/g)].map((m) => m[1] ?? "");
  const kept = /(?<!when\s+(?:\w+\.)?)\borigin\s+in\s*\(([^)]*)\)/i.exec(sql);
  if (kept) {
    const values = quoted(kept[1] ?? "");
    if (values.length > 0 && values.every((v) => !v.startsWith("acquired:")))
      return `Only the ${values.map((v) => labelLower(v)).join(" and ")} book: the acquired banks are left out`;
  }
  if (/(?<!when\s+(?:\w+\.)?)\borigin\s+not\s+like\s+'acquired:%'/i.test(sql)) return "The acquired banks are left out";
  const one = /(?<!when\s+(?:\w+\.)?)\borigin\s*=\s*'([^']+)'/i.exec(sql);
  if (one?.[1]) return `Only the ${labelLower(one[1])} book`;
  return null;
}

/**
 * Where a tile's figures come from, in one quiet line: the data month and the saved query by name, with
 * the query's id, its parameters and its SQL behind a disclosure; the number guard's note when it rewrote
 * the title. The run's time is the dashboard's, said once above the tiles.
 */
export function TileProvenance({ tile, result, asOf }: { tile: TileView; result: TileResult | undefined; asOf: string | null }) {
  const f = useFmt();
  const params = Object.entries(result?.parameters ?? tile.parameters);
  return (
    <div className="space-y-1 text-xs text-muted-foreground">
      {originScope(tile.sql) && <p className="max-w-prose text-foreground">{originScope(tile.sql)}.</p>}
      {tile.guardNote && (
        <p className="max-w-prose text-warning" role="note">
          The number guard rewrote this title: {tile.guardNote}
        </p>
      )}
      <details>
        <summary className="cursor-pointer">
          {asOf ? `${f.month(asOf)} data` : "Not run yet"},{" "}
          {tile.queryKey ? `saved query “${tile.queryTitle ?? label(tile.queryKey)}”` : "SQL written for this tile"}
          <span className="text-foreground">: SQL</span>
        </summary>
        <div className="space-y-1 pt-2">
          <p>
            {tile.queryKey ? <span className="break-all font-mono">{tile.queryKey}</span> : "Checked by the SQL guard at every run"}
            {params.length > 0 && `, with ${params.map(([k, v]) => `${label(k).toLowerCase()} ${paramWords(f, v)}`).join(", ")}`}
          </p>
          <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-sm bg-muted p-2 font-mono text-xs leading-relaxed text-foreground">
            {tile.sql}
          </pre>
        </div>
      </details>
    </div>
  );
}
