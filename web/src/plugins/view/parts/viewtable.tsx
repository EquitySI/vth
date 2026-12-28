import { useMemo, useState } from "react";
import { useT } from "../i18n";
import { Icon } from "../../../design/primitives/icons";
import css from "../../../design/primitives/viewtable.module.css";
import { formatSigned, formatValue, NO_VALUE, wayOf, type ViewFormatSpec, type ViewToneName } from "../../../design/primitives/viewformat";

// Table of a plugin's view (PLG-49). A cell is text: a string that looks like a link is only characters, and a long one is cut to
// one line while the whole text stays in the page for a screen reader and in the tooltip. The host sorts on a header press (the plugin is not
// told): aria-sort says which, the mark beside it says which way, and equal rows keep the order they came in. The header stays in
// view while the rows scroll, and the first column too when the table is wide.

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1).
const scrollable = { tabIndex: 0 } as const;

export type ViewCell = number | string | boolean | null;

export interface ViewTableColumn {
  key: string;
  title: string;
  align?: "start" | "end" | undefined;
  format?: ViewFormatSpec | undefined;
  /** A colour for the column, or `sign`: by the sign of each number, with the sign and an arrow written. */
  tone?: ViewToneName | "sign" | undefined;
}

export interface ViewTableProps {
  /** The table's name for a screen reader. */
  label: string;
  caption?: string | undefined;
  columns: readonly ViewTableColumn[];
  rows: readonly Record<string, ViewCell>[];
  /** The order the plugin asks for; a press on a header changes it in the host. */
  sort?: { key: string; dir: "asc" | "desc" } | undefined;
  /** Pixels of rows before the table scrolls inside itself. */
  maxHeight?: number | undefined;
}

type Sort = { key: string; dir: "asc" | "desc" } | null;

function compare(a: ViewCell | undefined, b: ViewCell | undefined): number {
  const none = (v: ViewCell | undefined) => v === null || v === undefined;
  if (none(a) || none(b)) {
    return none(a) === none(b) ? 0 : none(a) ? 1 : -1;
  }
  if (typeof a === "number" && typeof b === "number") {
    return a - b;
  }
  if (typeof a === "boolean" && typeof b === "boolean") {
    return Number(a) - Number(b);
  }
  return String(a).localeCompare(String(b), "en", { numeric: true, sensitivity: "base" });
}

export function ViewTable({ label, caption, columns, rows, sort: initial, maxHeight = 360 }: ViewTableProps) {
  const t = useT();
  const [sort, setSort] = useState<Sort>(initial ?? null);
  const order = useMemo(() => {
    const at = rows.map((_, index) => index);
    if (sort === null) {
      return at;
    }
    const sign = sort.dir === "asc" ? 1 : -1;
    // A missing value is last either way; equal values keep the order the plugin sent.
    return at.sort((i, j) => {
      const a = rows[i]?.[sort.key];
      const b = rows[j]?.[sort.key];
      const gap = (a === null || a === undefined ? 1 : 0) - (b === null || b === undefined ? 1 : 0);
      return gap !== 0 ? gap : sign * compare(a, b) || i - j;
    });
  }, [rows, sort]);
  const press = (key: string) => setSort((was) => (was?.key === key ? { key, dir: was.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }));
  const wide = columns.length > 4;

  return (
    <div className={css.table}>
      <div className={css.scroll} role="region" aria-label={label} {...scrollable} style={{ maxHeight }}>
        <table className={css.grid} data-wide={wide || undefined}>
          {caption ? (
            <caption className={css.caption} translate="no">
              {caption}
            </caption>
          ) : (
            <caption className={css.hiddenCaption} translate="no">
              {label}
            </caption>
          )}
          <thead>
            <tr>
              {columns.map((column) => {
                const on = sort?.key === column.key;
                return (
                  <th key={column.key} scope="col" className={css.head} data-align={column.align} aria-sort={on ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
                    <button type="button" className={css.sort} onClick={() => press(column.key)}>
                      <span translate="no">{column.title}</span>
                      {on ? <Icon name={sort.dir === "asc" ? "arrowUp" : "arrowDown"} size={14} /> : <span className={css.markSpace} aria-hidden="true" />}
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {order.map((at) => {
              const row = rows[at] ?? {};
              return (
                <tr key={at}>
                  {columns.map((column, c) => {
                    const cell = row[column.key] ?? null;
                    const text = typeof cell === "boolean" ? (cell ? t("Yes") : t("No")) : typeof cell === "number" ? (column.tone === "sign" ? formatSigned(cell, column.format) : formatValue(cell, column.format)) : cell === null ? NO_VALUE : cell;
                    const way = column.tone === "sign" && typeof cell === "number" ? wayOf(cell) : undefined;
                    const verbatim = typeof cell === "string";
                    const Tag = c === 0 ? "th" : "td";
                    return (
                      <Tag key={column.key} scope={c === 0 ? "row" : undefined} className={css.cell} data-align={column.align ?? (typeof cell === "number" ? "end" : undefined)} data-tone={column.tone === "sign" ? undefined : column.tone} data-way={way} data-none={cell === null || undefined}>
                        <span className={css.text} title={typeof text === "string" && text.length > 24 ? text : undefined} translate={verbatim ? "no" : undefined}>
                          {way && way !== "flat" ? <Icon name={way === "up" ? "arrowUp" : "arrowDown"} size={14} /> : null}
                          {text}
                        </span>
                      </Tag>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className={css.count}>{rows.length === 1 ? t("1 row") : t("{} rows", new Intl.NumberFormat("en-US").format(rows.length))}</p>
    </div>
  );
}
