/**
 * A table over query rows. Headers and codes get human labels, names from the data stay as written, numbers get the bank's
 * locale and right alignment, and a truncated list says so. Clickable rows work from the keyboard. A table wider than
 * the column it sits in becomes a list (CAU-2213: the page column narrows beside the docked Ask panel), so no column
 * hides behind a sideways scroll.
 */

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@databricks/appkit-ui/react";
import type { Row } from "@/types/api-types";
import { type Fmt, useFmt } from "@/hooks/use-fmt";
import { label, valueLabel } from "@/lib/format";

interface RowsTableProps {
  rows: Row[];
  columns?: string[];
  /** Per-column formatter; the default labels strings and localises numbers. */
  format?: Record<string, (value: unknown, row: Row) => string>;
  /** Header overrides where the dictionary label is not right for this table. */
  headers?: Record<string, string>;
  /** Columns whose long text may wrap. */
  wrap?: string[];
  limit?: number;
  /** Total rows that exist when the list given is already a page of them. */
  total?: number;
  /** A long list shows its first `limit` rows and a "Show all" button for the rest it already holds (CAU-2197). */
  expandable?: boolean;
  onRowClick?: (row: Row) => void;
}

const FLAG = /^(has|is)_/;

/** One cell as text, for the table and the phone list alike: a column's own format, then the shared rules. */
function cellText(f: Fmt, format: Record<string, (value: unknown, row: Row) => string>, c: string, r: Row): string {
  const v = r[c];
  if (format[c]) return format[c]!(v, r);
  // a yes/no column (`has_…`, `is_…`) the engine sends as 1 and 0 reads as words
  if (FLAG.test(c) && (v === 0 || v === 1)) return v === 1 ? "Yes" : "No";
  if (typeof v === "number") return Number.isInteger(v) ? f.int(v) : f.num(v, 2);
  if (typeof v === "boolean") return v ? "Yes" : "No";
  // a code takes its label, a name from the data stays as written ("ING", "bunq", "Zuid-Holland")
  return valueLabel(v);
}

export function RowsTable({ rows, columns, format = {}, headers = {}, wrap = [], limit = 50, total, expandable = false, onRowClick }: RowsTableProps) {
  const f = useFmt();
  const [open, setOpen] = useState(false);
  const cols = columns ?? Object.keys(rows[0] ?? {});
  const isNum = (c: string) => rows.some((r) => typeof r[c] === "number");
  const canExpand = expandable && rows.length > limit;
  const shown = canExpand && open ? rows : rows.slice(0, limit);
  const all = total ?? rows.length;
  const cell = (c: string, r: Row): string => cellText(f, format, c, r);
  // the width the table needs, measured once it is drawn, and the width its column gives it
  const box = useRef<HTMLDivElement>(null);
  const [need, setNeed] = useState<number | null>(null);
  const [room, setRoom] = useState<number | null>(null);
  const shape = `${cols.join("|")}#${shown.length}`;
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new shape of rows is measured again
  useLayoutEffect(() => setNeed(null), [shape, rows]);
  useLayoutEffect(() => {
    const table = box.current?.querySelector("table");
    if (need === null && table) setNeed(table.scrollWidth);
  });
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => setRoom(el.clientWidth));
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const asList = need !== null && room !== null && need > room + 1;
  return (
    <div className="space-y-2">
      <div ref={box} className="overflow-x-auto">
        {asList ? (
          <RowsList rows={shown} columns={cols} formats={format} headers={headers} limit={shown.length} onRowClick={onRowClick} />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                {cols.map((c) => (
                  <TableHead key={c} className={isNum(c) ? "whitespace-normal text-right" : "whitespace-normal"}>
                    {headers[c] ?? label(c)}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown.map((r, i) => (
                <TableRow
                  // biome-ignore lint/suspicious/noArrayIndexKey: query rows carry no id and the list is replaced whole, never reordered
                  key={i}
                  onClick={onRowClick ? () => onRowClick(r) : undefined}
                  onKeyDown={
                    onRowClick
                      ? (e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            onRowClick(r);
                          }
                        }
                      : undefined
                  }
                  tabIndex={onRowClick ? 0 : undefined}
                  role={onRowClick ? "button" : undefined}
                  className={onRowClick ? "cursor-pointer" : ""}
                >
                  {cols.map((c) => (
                    <TableCell key={c} className={isNum(c) ? "num text-right" : wrap.includes(c) ? "min-w-64 whitespace-normal" : "whitespace-nowrap"}>
                      {cell(c, r)}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
      {canExpand ? (
        <div className="flex items-center gap-3 text-xs text-muted-foreground">
          {!open && (
            <span>
              The first {f.int(shown.length)} of {f.int(all)} rows.
            </span>
          )}
          <Button variant="outline" size="sm" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
            {open ? `Show the first ${f.int(limit)}` : all > rows.length ? `Show the first ${f.int(rows.length)}` : `Show all ${f.int(rows.length)}`}
          </Button>
          {open && all > rows.length && (
            <span>
              The first {f.int(rows.length)} of {f.int(all)} rows.
            </span>
          )}
        </div>
      ) : (
        all > shown.length && (
          <p className="text-xs text-muted-foreground">
            The first {f.int(shown.length)} of {f.int(all)} rows.
          </p>
        )
      )}
    </div>
  );
}

/** In a narrow container a table becomes a list: the first column heads each row, the others follow as label and value. */
export function RowsList({
  rows,
  columns,
  formats,
  limit,
  headers = {},
  onRowClick,
}: {
  rows: Row[];
  columns: string[];
  formats: Record<string, (v: unknown, r: Row) => string>;
  limit: number;
  /** Header overrides, as the table takes them. */
  headers?: Record<string, string>;
  /** A row that opens something, as the table's rows do: by click or from the keyboard. */
  onRowClick?: (row: Row) => void;
}) {
  // the table's own cell rule, so a phone reads what the desktop does
  const f = useFmt();
  const show = (c: string, r: Row) => cellText(f, formats, c, r);
  const [head, ...rest] = columns;
  return (
    <ol className="divide-y">
      {rows.slice(0, limit).map((r, i) => (
        <li
          // biome-ignore lint/suspicious/noArrayIndexKey: stored rows carry no id and are replaced whole
          key={i}
          className={`space-y-1 py-2 ${onRowClick ? "cursor-pointer hover:bg-muted/50" : ""}`}
          onClick={onRowClick ? () => onRowClick(r) : undefined}
          onKeyDown={
            onRowClick
              ? (e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onRowClick(r);
                  }
                }
              : undefined
          }
          tabIndex={onRowClick ? 0 : undefined}
          role={onRowClick ? "button" : undefined}
        >
          <p className="text-sm font-medium">{head ? show(head, r) : ""}</p>
          <dl className="grid max-w-sm grid-cols-2 gap-x-2 text-xs">
            {rest.map((c) => (
              <div key={c} className="contents">
                <dt className="text-muted-foreground">{headers[c] ?? label(c)}</dt>
                <dd className="num text-end">{show(c, r)}</dd>
              </div>
            ))}
          </dl>
        </li>
      ))}
    </ol>
  );
}
