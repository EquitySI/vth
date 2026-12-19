import css from "./datagrid.module.css";
import { useDevice } from "./device";
import { Icon } from "./icons";

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

export interface DataGridColumn {
  key: string;
  header: string;
  /** Numbers sit at the end. */
  align?: "start" | "end" | undefined;
}

export interface DataGridProps {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  columns: readonly DataGridColumn[];
  /** The cells as text, formatted by the screen. A row is as long as `columns`. */
  rows: readonly (readonly string[])[];
  /** The column the rows are sorted by. */
  sort?: { key: string; asc: boolean } | null | undefined;
  /** Sort by a column; without it no header is a button. */
  onSort?: ((key: string) => void) | undefined;
  /** On the app: show this many rows and scroll the rest inside the grid, with the header kept in view. The PC's page
   * scrolls instead, so a page of rows is never a box that scrolls inside a page that scrolls too. */
  visibleRows?: number | undefined;
}

/** The rows of a dataset or of a query: dense, sortable, scrolling sideways inside itself on every width. */
export function DataGrid({ label, columns, rows, sort, onSort, visibleRows }: DataGridProps) {
  const { platform } = useDevice();
  return (
    <div className={css.wrap}>
      <div
        className={css.scroll}
        role="region"
        aria-label={label}
        style={visibleRows && platform === "app" ? { maxHeight: `calc(var(--target-row) * ${visibleRows + 1})` } : undefined}
        {...scrollable}
      >
        <table className={css.table} data-touch={platform === "app" || undefined}>
          <caption className={css.caption}>{label}</caption>
          <thead>
            <tr>
              {columns.map((column) => (
                <th
                  key={column.key}
                  scope="col"
                  className={css.head}
                  data-align={column.align}
                  aria-sort={sort?.key === column.key ? (sort.asc ? "ascending" : "descending") : undefined}
                >
                  {onSort ? (
                    <button type="button" className={css.sort} onClick={() => onSort(column.key)}>
                      <span>{column.header}</span>
                      {sort?.key === column.key ? <Icon name={sort.asc ? "arrowUp" : "arrowDown"} size={14} /> : null}
                    </button>
                  ) : (
                    column.header
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((cells, index) => (
              <tr key={`${index}:${cells[0] ?? ""}`} className={css.row}>
                {cells.map((cell, at) => (
                  <td key={columns[at]?.key ?? at} className={css.cell} data-align={columns[at]?.align}>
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
