import { Fragment, type ReactNode } from "react";
import { Checkbox } from "./controls";
import css from "./densetable.module.css";
import { HintButton } from "./hint";
import { Icon } from "./icons";

// Two tables that keep one line per row. DenseTable compares many objects: sortable, a row opens (the whole row
// is the target) or expands, up to N rows can be picked. DiffTable puts the picked ones side by side and marks the
// rows that differ. Neither turns into cards: a narrow container drops the columns marked `drop`, then scrolls
// inside itself.

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

export interface DenseColumn<T> {
  key: string;
  header: string;
  /** What a short header means, read after it: "Lev." and then "max leverage". */
  means?: string | undefined;
  /** What the column's figure is: asked of its header by hover, focus or tap. */
  hint?: string | undefined;
  cell: (row: T) => ReactNode;
  align?: "start" | "end" | undefined;
  sortable?: boolean | undefined;
  /** Left out on a narrow container: 1 goes first (below 760 px), then 2 (below 620 px). The row's own view
   * still shows it. */
  drop?: 1 | 2 | undefined;
  /** The column's share of the table's width, in percent: tables stacked one under another line up. */
  share?: number | undefined;
  /** The name of the row: its row header, and the button when the table opens rows. */
  primary?: boolean | undefined;
  /** One line cut with an ellipsis, taking the room that is left. */
  clip?: boolean | undefined;
  /** The whole text of a clipped cell, shown on hover. */
  full?: ((row: T) => string) | undefined;
  /** The cell holds a control of its own: it stays above the row's target. */
  control?: boolean | undefined;
}

export interface DenseTableProps<T> {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  columns: DenseColumn<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  onOpen?: ((row: T) => void) | undefined;
  /** Read after the row's name: "Open profile binance_spot". */
  openLabel?: ((row: T) => string) | undefined;
  /** The row whose details are shown beside the table. */
  current?: string | null | undefined;
  /** The row that is open under itself: `onOpen` toggles it. */
  expanded?: { key: string | null; detail: (row: T) => ReactNode } | undefined;
  picks?:
    | {
        picked: readonly string[];
        limit: number;
        onToggle: (key: string) => void;
        label: (row: T) => string;
        disabled?: ((row: T) => boolean) | undefined;
        /** No tick can change: what they feed is running. */
        locked?: boolean | undefined;
      }
    | undefined;
  sort?: { key: string | null; asc: boolean; onSort: (key: string) => void } | undefined;
}

export function DenseTable<T>(props: DenseTableProps<T>) {
  const { label, columns, rows, rowKey, onOpen, current, expanded, picks, sort } = props;
  const span = columns.length + (picks ? 1 : 0);
  return (
    <div className={css.wrap}>
      <div className={css.scroll} role="region" aria-label={label} {...scrollable}>
        <table className={css.table}>
          <caption className={css.hidden}>{label}</caption>
          <thead>
            <tr>
              {picks ? (
                <th scope="col" className={css.head} data-pick>
                  <span className={css.hidden}>Pick</span>
                </th>
              ) : null}
              {columns.map((column) => {
                const sorted = sort?.key === column.key;
                const title = (
                  <>
                    {column.header}
                    {column.means ? <span className={css.hidden}>{` (${column.means})`}</span> : null}
                  </>
                );
                return (
                  <th
                    key={column.key}
                    {...(column.share ? { width: `${column.share}%` } : {})}
                    scope="col"
                    className={css.head}
                    data-align={column.align}
                    data-drop={column.drop}
                    aria-sort={sorted ? (sort?.asc ? "ascending" : "descending") : undefined}
                  >
                    {column.hint !== undefined ? (
                      <HintButton lines={[column.hint]} className={css.sortButton} onPress={column.sortable && sort ? () => sort.onSort(column.key) : undefined}>
                        {title}
                        {sorted ? <Icon name={sort?.asc ? "arrowUp" : "arrowDown"} size={14} /> : null}
                      </HintButton>
                    ) : column.sortable && sort ? (
                      <button type="button" className={css.sortButton} onClick={() => sort.onSort(column.key)}>
                        {title}
                        {sorted ? <Icon name={sort.asc ? "arrowUp" : "arrowDown"} size={14} /> : null}
                      </button>
                    ) : (
                      title
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const key = rowKey(row);
              const picked = picks?.picked.includes(key) ?? false;
              const isCurrent = current === key;
              const isOpen = expanded?.key === key;
              return (
                <Fragment key={key}>
                  <tr
                    className={css.row}
                    data-current={isCurrent || undefined}
                    data-picked={picked || undefined}
                    data-press={onOpen ? true : undefined}
                  >
                    {picks ? (
                      <td className={css.cell} data-pick data-control>
                        <Checkbox
                          label={picks.label(row)}
                          hideLabel
                          checked={picked}
                          disabled={picks.locked || (!picked && (picks.picked.length >= picks.limit || (picks.disabled?.(row) ?? false)))}
                          onChange={() => picks.onToggle(key)}
                        />
                      </td>
                    ) : null}
                    {columns.map((column) => {
                      const content = column.clip ? (
                        <span className={css.clip} title={column.full?.(row)}>
                          {column.cell(row)}
                        </span>
                      ) : (
                        column.cell(row)
                      );
                      const shared = {
                        className: css.cell,
                        "data-align": column.align,
                        "data-drop": column.drop,
                        "data-clip": column.clip || undefined,
                        "data-control": column.control || undefined,
                      };
                      if (!column.primary) {
                        return (
                          <td key={column.key} {...shared}>
                            {content}
                          </td>
                        );
                      }
                      return (
                        <th key={column.key} scope="row" {...shared} data-primary>
                          {onOpen ? (
                            <button
                              type="button"
                              className={css.openButton}
                              aria-current={isCurrent ? "true" : undefined}
                              aria-expanded={expanded ? isOpen : undefined}
                              onClick={() => onOpen(row)}
                            >
                              {expanded ? <Icon name={isOpen ? "chevronDown" : "chevronRight"} size={14} /> : null}
                              {content}
                              {props.openLabel ? <span className={css.hidden}>{`. ${props.openLabel(row)}`}</span> : null}
                            </button>
                          ) : (
                            content
                          )}
                        </th>
                      );
                    })}
                  </tr>
                  {expanded && isOpen ? (
                    <tr className={css.detailRow}>
                      <td className={css.detail} colSpan={span}>
                        {expanded.detail(row)}
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export interface DiffRow {
  label: string;
  /** One value per column, in the order of `columns`. */
  values: readonly string[];
  differs: boolean;
}

export interface DiffTableProps {
  label: string;
  columns: readonly string[];
  rows: readonly DiffRow[];
  /** A column's name opens it. */
  onOpen?: ((column: string) => void) | undefined;
}

/** A row that differs has a bar, a "≠" and the word for a screen reader; the others are muted. */
export function DiffTable({ label, columns, rows, onOpen }: DiffTableProps) {
  return (
    <div className={css.wrap}>
      <div className={css.scroll} role="region" aria-label={label} {...scrollable}>
        <table className={css.table} data-diff>
          <caption className={css.hidden}>{label}</caption>
          <thead>
            <tr>
              <th scope="col" className={css.head}>
                Rule
              </th>
              {columns.map((column) => (
                <th key={column} scope="col" className={css.head} data-column>
                  {onOpen ? (
                    <button type="button" className={css.columnButton} onClick={() => onOpen(column)}>
                      {column}
                    </button>
                  ) : (
                    column
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.label} className={css.diffRow} data-differs={row.differs || undefined}>
                <th scope="row" className={css.ruleCell}>
                  {row.label}
                  {row.differs ? (
                    <>
                      <span className={css.mark} aria-hidden="true">
                        {" ≠"}
                      </span>
                      <span className={css.hidden}>, differs</span>
                    </>
                  ) : null}
                </th>
                {row.values.map((value, index) => (
                  <td key={columns[index] ?? index} className={css.valueCell} dir="auto">
                    {value}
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
