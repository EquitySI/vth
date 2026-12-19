import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import css from "./livetable.module.css";

// A compact table for numbers that change under the eye (PLG-05): one line per row, the head kept in view while the rows
// scroll inside the table, a row that just changed marked in words and by a tint, and an optional totals row that stays
// at the bottom. It does not turn into cards: the plugins are on the PC only.

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

export interface LiveColumn<T> {
  key: string;
  header: string;
  cell: (row: T) => ReactNode;
  align?: "start" | "end" | undefined;
  /** The row's name: its row header. */
  primary?: boolean | undefined;
  /** The column's share of the width, in percent. */
  share?: number | undefined;
  /** A name that may be longer than its column: it takes the room that is left and ends in an ellipsis. */
  clip?: boolean | undefined;
}

export interface LiveTableProps<T> {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  columns: readonly LiveColumn<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  /** Show this many rows and scroll the rest inside the table; a line under it says how many are showing. */
  visibleRows?: number | undefined;
  /** A row that just changed: tinted for a moment. The screen says so in words as well. */
  marked?: ((row: T) => boolean) | undefined;
  /** The numbers are not live: the table is grey. */
  stale?: boolean | undefined;
  /** A last row, one cell per column, that stays in view at the bottom. */
  foot?: readonly ReactNode[] | undefined;
}

/** The height of the head, the first `count` rows and the totals row as drawn: a row of two lines is taller than one. null
 * before the first draw (or where nothing is laid out), and then the box is sized as if every row were one line. */
function useShownHeight(count: number | undefined, deps: readonly unknown[]) {
  const box = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number | null>(null);
  useLayoutEffect(() => {
    const element = box.current;
    if (count === undefined || element === null) {
      setHeight(null);
      return;
    }
    const shown = [...element.querySelectorAll("tbody > tr")].slice(0, count);
    const rows = shown.reduce((sum, row) => sum + row.getBoundingClientRect().height, 0);
    const head = element.querySelector("thead")?.getBoundingClientRect().height ?? 0;
    const total = element.querySelector("tfoot")?.getBoundingClientRect().height ?? 0;
    const frame = element.offsetHeight - element.clientHeight;
    setHeight(rows > 0 ? Math.ceil(head + rows + total + frame) : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- measured again whenever the rows or the columns change
  }, [count, ...deps]);
  return { box, height };
}

export function LiveTable<T>({ label, columns, rows, rowKey, visibleRows, marked, stale = false, foot }: LiveTableProps<T>) {
  const { box, height } = useShownHeight(visibleRows, [rows, columns, foot]);
  return (
    <div className={css.wrap} data-stale={stale || undefined}>
      <div
        ref={box}
        className={css.scroll}
        role="region"
        aria-label={label}
        style={visibleRows ? { maxHeight: height === null ? `calc(var(--target-row) * ${visibleRows + (foot ? 2 : 1)})` : `${height}px` } : undefined}
        {...scrollable}
      >
        <table className={css.table}>
          <caption className={css.hidden}>{label}</caption>
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column.key} scope="col" className={css.head} data-align={column.align} {...(column.share ? { width: `${column.share}%` } : {})}>
                  {column.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={rowKey(row)} className={css.row} data-marked={marked?.(row) || undefined}>
                {columns.map((column) =>
                  column.primary ? (
                    <th key={column.key} scope="row" className={css.cell} data-align={column.align} data-clip={column.clip || undefined} data-primary>
                      {column.cell(row)}
                    </th>
                  ) : (
                    <td key={column.key} className={css.cell} data-align={column.align} data-clip={column.clip || undefined}>
                      {column.cell(row)}
                    </td>
                  ),
                )}
              </tr>
            ))}
          </tbody>
          {foot ? (
            <tfoot>
              <tr>
                {foot.map((cell, index) => (
                  <td key={columns[index]?.key ?? index} className={css.total} data-align={columns[index]?.align}>
                    {cell}
                  </td>
                ))}
              </tr>
            </tfoot>
          ) : null}
        </table>
      </div>
      {visibleRows !== undefined && rows.length > visibleRows ? (
        <p className={css.more}>{`Showing ${visibleRows} of ${rows.length}, scroll for more`}</p>
      ) : null}
    </div>
  );
}
