import css from "./scrolltable.module.css";

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

export interface ScrollTableProps {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  head: readonly string[];
  /** The cells as text, formatted by the screen. A row is as long as `head`. */
  rows: readonly (readonly string[])[];
  /** Per column: numbers sit at the end. Missing entries start. */
  align?: readonly ("start" | "end")[] | undefined;
  /** Keep the first column in view while the others scroll: the symbol of a row of numbers. */
  stickyFirst?: boolean | undefined;
  /** Show this many rows and scroll the rest inside the table, with the header kept in view. */
  visibleRows?: number | undefined;
}

/** A table of figures that keeps its columns and scrolls sideways inside itself, on every width: a data
 * preview, a statistics table. Unlike Table it never turns its rows into cards. */
export function ScrollTable({ label, head, rows, align = [], stickyFirst = false, visibleRows }: ScrollTableProps) {
  return (
    <div className={css.wrap}>
      <div
        className={css.scroll}
        role="region"
        aria-label={label}
        style={visibleRows ? { maxHeight: `calc(var(--target-row) * ${visibleRows + 1})` } : undefined}
        {...scrollable}
      >
        <table className={css.table}>
          <caption className={css.caption}>{label}</caption>
          <thead>
            <tr>
              {head.map((title, column) => (
                <th
                  key={title}
                  scope="col"
                  className={css.head}
                  data-align={align[column]}
                  data-sticky={(stickyFirst && column === 0) || undefined}
                >
                  {title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((cells, index) => (
              <tr key={`${index}:${cells[0] ?? ""}`} className={css.row}>
                {cells.map((cell, column) => (
                  <td
                    key={head[column] ?? column}
                    className={css.cell}
                    data-align={align[column]}
                    data-sticky={(stickyFirst && column === 0) || undefined}
                  >
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
