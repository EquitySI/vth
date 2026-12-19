import { useId, useMemo, useState, type ReactNode } from "react";
import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./markdowntable.module.css";
import type { Span } from "./richparse";

// A table in a reply: compact, one line a row, a sideways scroll inside its own box (never the page). A table of more
// than 8 rows shows the first 8 and "Show all 40 rows"; opened, it keeps its header while it scrolls inside a box of
// its own on the phone and the tablet; on the PC it grows with the transcript, the one region that scrolls. A header
// sorts its column (ascending, descending, as written) and says which in `aria-sort`.

export const COLLAPSED_ROWS = 8;

// A box that scrolls sideways takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

type Direction = "ascending" | "descending";

/** What a cell says in plain words: for sorting and for a screen reader. */
export function cellText(spans: readonly Span[]): string {
  return spans.map((span) => span.text).join("");
}

/** The figure in a cell: a sign, digits and a point; "+12.4 %" is 12.4 and "1,200" is 1200. Null when it holds none. */
export function figureOf(text: string): number | null {
  const found = /[+\-\u2212]?\d[\d,]*\.?\d*/.exec(text);
  if (!found) {
    return null;
  }
  const value = Number(found[0].replace(/,/g, "").replace("\u2212", "-"));
  return Number.isFinite(value) ? value : null;
}

/** The rows in the order a header asks for; a stable sort, so equal rows keep the order they were written in. */
export function sortRows<T>(rows: readonly T[], text: (row: T) => string, numeric: boolean, direction: Direction | null): T[] {
  if (direction === null) {
    return [...rows];
  }
  const sign = direction === "ascending" ? 1 : -1;
  return rows
    .map((row, at) => ({ row, at, value: text(row) }))
    .sort((a, b) => {
      const x = numeric ? figureOf(a.value) : null;
      const y = numeric ? figureOf(b.value) : null;
      const by = numeric ? (x === null && y === null ? 0 : x === null ? 1 : y === null ? -1 : (x - y) * sign) : a.value.localeCompare(b.value, "en", { numeric: true }) * sign;
      return by !== 0 ? by : a.at - b.at;
    })
    .map((entry) => entry.row);
}

export interface MarkdownTableProps {
  head: readonly string[];
  rows: readonly (readonly (readonly Span[])[])[];
  numeric: readonly boolean[];
  /** Draws what a cell holds (text, code, a link to a page). */
  cell: (spans: readonly Span[]) => ReactNode;
  /** How many rows show before "Show all". */
  collapsedRows?: number | undefined;
  /** Drawn with every row from the start (the gallery). */
  expanded?: boolean | undefined;
  /** The table's name for a screen reader, when it has one. */
  label?: string | undefined;
}

export function MarkdownTable({ head, rows, numeric, cell, collapsedRows = COLLAPSED_ROWS, expanded = false, label }: MarkdownTableProps) {
  const [open, setOpen] = useState(expanded);
  const { platform } = useDevice();
  const [sort, setSort] = useState<{ column: number; direction: Direction } | null>(null);
  const id = useId();
  const ordered = useMemo(
    () => (sort ? sortRows(rows, (row) => cellText(row[sort.column] ?? []), numeric[sort.column] === true, sort.direction) : [...rows]),
    [rows, sort, numeric],
  );
  const long = rows.length > collapsedRows;
  const shown = long && !open ? ordered.slice(0, collapsedRows) : ordered;
  const press = (column: number) => {
    setSort(sort?.column !== column ? { column, direction: "ascending" } : sort.direction === "ascending" ? { column, direction: "descending" } : null);
  };
  const name = label ?? `Table: ${head.join(", ")}`;
  return (
    <div className={css.table}>
      <div className={css.box} role="group" aria-label={name} {...scrollable} data-tall={(long && open && platform !== "pc") || undefined}>
        <table className={css.grid} aria-rowcount={rows.length + 1}>
          <thead>
            <tr>
              {head.map((title, column) => {
                const sorted = sort?.column === column ? sort.direction : undefined;
                return (
                  <th key={column} scope="col" data-numeric={numeric[column] || undefined} aria-sort={sorted ?? "none"}>
                    <button type="button" className={css.sort} onClick={() => press(column)}>
                      {title}
                      <span className={css.arrow} data-on={sorted ? true : undefined} aria-hidden="true">
                        <Icon name={sorted === "descending" ? "arrowDown" : "arrowUp"} size={14} />
                      </span>
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody id={id}>
            {shown.map((row, at) => (
              <tr key={at}>
                {head.map((_, column) => (
                  <td key={column} data-numeric={numeric[column] || undefined}>
                    {cell(row[column] ?? [])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {long ? (
        <div className={css.foot}>
          <span className={css.count} role="status">
            {open ? `All ${rows.length} rows` : `First ${collapsedRows} of ${rows.length} rows`}
          </span>
          <button type="button" className={css.more} aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
            {open ? `Show first ${collapsedRows} rows` : `Show all ${rows.length} rows`}
          </button>
        </div>
      ) : null}
    </div>
  );
}
