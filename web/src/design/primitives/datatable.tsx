import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useT } from "../../i18n";
import { Button } from "./controls";
import css from "./datatable.module.css";
import { Icon, type IconName } from "./icons";
import loading from "./loading.module.css";
import { Menu, type MenuGroup } from "./menu";
import { RowMenu } from "./rowmenu";

// The one dense table of every list (UX-05, decision 6). A row is 32 px and one line: a cell that is longer is cut with
// an ellipsis and says the whole text on hover. The header is 28 px and sticks. Columns have a priority: when the card
// is narrower than the columns need, the highest numbers go first (3, then 2) and a Columns menu can bring them back;
// priority 1 never goes. It never scrolls sideways. A list of more than WINDOW_FROM rows draws only the rows that are in
// view, so a thousand rows cost as little as twenty.
//
// Keyboard: the table is one tab stop (the row that has the focus); Up and Down, Home and End move it, Space picks the
// row, Enter opens it, Escape clears the picks.

export const ROW_HEIGHT = 32;
export const HEAD_HEIGHT = 28;
/** Fixed parts of a row: the checkbox and the row menu. */
const PICK_WIDTH = 36;
const MENU_WIDTH = 36;
/** From this many rows the table draws only those in view. */
export const WINDOW_FROM = 200;
const OVERSCAN = 6;
// The window moves in steps of this many rows, so a slow wheel does not draw the table again at every pixel.
const STRIDE = 6;
const stepped = (scrollTop: number) => Math.floor(scrollTop / (ROW_HEIGHT * STRIDE)) * ROW_HEIGHT * STRIDE;
const FALLBACK_VIEW = 560;
const SKELETON_ROWS = 8;
const FLEX_MIN = 140;

export type ColumnPriority = 1 | 2 | 3;

/** What a cell is told about its row. */
export interface CellContext {
  /** 0 when the row has the focus: a control inside the cell is a tab stop only then, so the table is one tab stop. */
  tab: 0 | -1;
  /** The row's position in the list. */
  index: number;
}

export interface DataColumn<T> {
  id: string;
  label: string;
  align?: "start" | "end" | undefined;
  /** 1 stays; 2 goes below about 1100 px of card; 3 goes first. */
  priority: ColumnPriority;
  sortable?: boolean | undefined;
  /** Pixels. Left out, the column takes what the fixed ones leave (at least FLEX_MIN). */
  width?: number | undefined;
  /** For a column with no `width`: the least it needs (the name: 200). */
  minWidth?: number | undefined;
  render: (row: T, context: CellContext) => ReactNode;
  /** The whole text of the cell, said on hover when the cell is cut. */
  title?: ((row: T) => string | undefined) | undefined;
  /** What the column's figure is: said on hover over the header. */
  hint?: string | undefined;
  /** The name of the row: its row header, and the link that opens the row. */
  primary?: boolean | undefined;
}

/** The columns that are drawn: the ones wanted that fit in `available` pixels. Pure, so it is tested. */
export function fitColumns<T>(
  columns: readonly DataColumn<T>[],
  wanted: readonly string[] | null,
  available: number,
  fixed: number,
): { shown: string[]; noRoom: string[] } {
  const asked = columns.filter((column) => column.priority === 1 || wanted === null || wanted.includes(column.id));
  const widthOf = (column: DataColumn<T>) => column.width ?? column.minWidth ?? FLEX_MIN;
  let total = fixed + asked.reduce((sum, column) => sum + widthOf(column), 0);
  const gone = new Set<string>();
  if (available > 0) {
    // Highest priority number first; within one, the one furthest right.
    const order = [...asked].reverse().sort((a, b) => b.priority - a.priority);
    for (const column of order) {
      if (total <= available || column.priority === 1) {
        break;
      }
      gone.add(column.id);
      total -= widthOf(column);
    }
  }
  return {
    shown: asked.filter((column) => !gone.has(column.id)).map((column) => column.id),
    noRoom: asked.filter((column) => gone.has(column.id)).map((column) => column.id),
  };
}

const STORE_KEY = "vth.cols.";

function readChoice(id: string): string[] | null {
  try {
    const text = window.localStorage.getItem(STORE_KEY + id);
    const parsed: unknown = text ? JSON.parse(text) : null;
    return Array.isArray(parsed) && parsed.every((item) => typeof item === "string") ? (parsed as string[]) : null;
  } catch {
    return null;
  }
}

export interface ColumnChoice {
  /** The ids the viewer chose, or null for the defaults. */
  wanted: string[] | null;
  /** Columns the choice asks for that have no room at this width. */
  noRoom: string[];
  toggle: (id: string, all: readonly string[]) => void;
  reset: () => void;
  reportNoRoom: (ids: string[]) => void;
}

/** Which columns a list shows is kept in the viewer's own browser, under `vth.cols.<list>`, not in the address: the
 * address is for what is listed (filters, sort, page), not for how the person likes it drawn. */
export function useColumnChoice(list: string): ColumnChoice {
  const [wanted, setWanted] = useState<string[] | null>(() => readChoice(list));
  const [noRoom, setNoRoom] = useState<string[]>([]);
  const save = useCallback(
    (next: string[] | null) => {
      setWanted(next);
      try {
        if (next === null) {
          window.localStorage.removeItem(STORE_KEY + list);
        } else {
          window.localStorage.setItem(STORE_KEY + list, JSON.stringify(next));
        }
      } catch {
        // The choice then lasts until the page closes.
      }
    },
    [list],
  );
  const toggle = useCallback(
    (id: string, all: readonly string[]) => {
      setWanted((was) => {
        const base = was ?? [...all];
        const next = base.includes(id) ? base.filter((item) => item !== id) : all.filter((item) => item === id || base.includes(item));
        try {
          window.localStorage.setItem(STORE_KEY + list, JSON.stringify(next));
        } catch {
          // See above.
        }
        return next;
      });
    },
    [list],
  );
  const reportNoRoom = useCallback((ids: string[]) => setNoRoom((was) => (was.join() === ids.join() ? was : ids)), []);
  return { wanted, noRoom, toggle, reset: () => save(null), reportNoRoom };
}

export interface DataSelection {
  selected: readonly string[];
  onToggle: (key: string) => void;
  /** Left out, the header has no "all" box (a list that picks at most six cannot pick every row). */
  onToggleAll?: ((keys: string[], on: boolean) => void) | undefined;
  /** "Select run r_5a0b9c12": the checkbox's name. */
  rowLabel: (key: string) => string;
  /** A row that cannot be picked. */
  disabled?: ((key: string) => boolean) | undefined;
  onClear?: (() => void) | undefined;
}

export interface DataFooter {
  /** The page shown, from 1. Left out for a list that is not paged. */
  page?: number | undefined;
  pageSize?: number | undefined;
  pageSizes?: readonly number[] | undefined;
  total: number;
  onPage?: ((page: number) => void) | undefined;
  onPageSize?: ((size: number) => void) | undefined;
  /** What a row is, plural: "runs". The count reads "Rows 1 to 20 of 42". */
  noun?: string | undefined;
}

export interface DataTableProps<T> {
  /** The table's name, read by screen readers. */
  label: string;
  columns: readonly DataColumn<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  /** The columns the viewer asked for (see `useColumnChoice`); null shows all that fit. */
  choice?: ColumnChoice | undefined;
  sort?: { key: string | null; asc: boolean; onSort: (key: string) => void } | undefined;
  selection?: DataSelection | undefined;
  onOpen?: ((row: T) => void) | undefined;
  /** "Open run r_5a0b9c12", read after the row's name. */
  openLabel?: ((row: T) => string) | undefined;
  /** The "..." menu at the end of each row: the verbs of the row. "Open" (with `onOpen`) comes first and "Copy id"
   * (with `copyId`) last; both are done here. */
  rowMenu?: ((row: T) => MenuGroup[]) | undefined;
  /** A promise it returns, or the reads the action starts, keep the row's menu button busy (a spinner, no second press) until the answer arrives. */
  onRowAction?: ((row: T, action: string) => unknown) | undefined;
  /** A row whose action is on its way, drawn so (the gallery): its menu button shows the spinner. */
  busyRow?: ((row: T) => boolean) | undefined;
  /** The id that "Copy id" puts on the clipboard. */
  copyId?: ((row: T) => string) | undefined;
  /** A row that heads the rows under it (an account's positions): tinted, its figures in bold. */
  heading?: ((row: T) => boolean) | undefined;
  /** A row that just arrived or changed: tinted until the list is read again. */
  fresh?: ((row: T) => boolean) | undefined;
  /** The rows are on their way: placeholders in the columns, the header stays. */
  loading?: boolean | undefined;
  /** The wait is long. */
  slow?: boolean | undefined;
  /** Drawn in the body when there are no rows (nothing yet, or nothing matches). */
  empty?: ReactNode;
  /** A notice inside the frame, above the header: the list could not be refreshed. */
  banner?: ReactNode;
  footer?: DataFooter | undefined;
  /** Draw only the rows in view. Left out: on from WINDOW_FROM rows. */
  windowed?: boolean | undefined;
  /** The row to start with the focus on, and a row that is open beside the table. */
  current?: string | null | undefined;
  /** For the gallery: a row opens its menu at first. */
  menuOpenRow?: string | undefined;
}

// The width before the frame was measured. A first draw of every column would make a table wider than its frame, and
// a phone's browser widens the page to the table (window.innerWidth jumps), so the screen swaps to the PC's and back.
const UNMEASURED = -1;

interface Layout {
  width: number;
  height: number;
}

function useSize(): [(node: HTMLElement | null) => void, Layout] {
  const [node, setNode] = useState<HTMLElement | null>(null);
  const [size, setSize] = useState<Layout>({ width: UNMEASURED, height: 0 });
  useLayoutEffect(() => {
    if (!node) {
      return undefined;
    }
    const read = () => {
      const box = node.getBoundingClientRect();
      setSize((was) => (was.width === Math.round(box.width) && was.height === Math.round(box.height) ? was : { width: Math.round(box.width), height: Math.round(box.height) }));
    };
    read();
    if (typeof ResizeObserver === "undefined") {
      return undefined;
    }
    const watch = new ResizeObserver(read);
    watch.observe(node);
    return () => watch.disconnect();
  }, [node]);
  return [setNode, size];
}

/** The buttons inside a row that the arrow keys reach: not the name, which Enter opens. */
function rowStops(row: HTMLElement): HTMLButtonElement[] {
  return [...row.querySelectorAll("button")].filter((button) => !button.classList.contains(css.link ?? "") && !button.disabled);
}

export function DataTable<T>(props: DataTableProps<T>) {
  const { label, columns, rows, rowKey, choice, sort, selection, onOpen, rowMenu, onRowAction, copyId, fresh, footer } = props;
  const t = useT();
  const id = useId();
  const [frame, size] = useSize();
  const scroller = useRef<HTMLDivElement>(null);
  const [top, setTop] = useState(0);
  const [focusAt, setFocusAt] = useState(0);
  const wantsFocus = useRef(false);

  const hasMenu = rowMenu !== undefined || onOpen !== undefined || copyId !== undefined;
  const windowed = props.windowed ?? rows.length > WINDOW_FROM;
  const fixed = (selection ? PICK_WIDTH : 0) + (hasMenu ? MENU_WIDTH : 0);
  const unmeasured = size.width === UNMEASURED;
  const fitted = useMemo(
    () => fitColumns(columns, choice?.wanted ?? null, unmeasured ? 1 : size.width, fixed),
    [columns, choice?.wanted, unmeasured, size.width, fixed],
  );
  // Until it is measured only the columns that never go are drawn, and nothing is "without room" yet.
  const shown = fitted.shown;
  const noRoom = useMemo(() => (unmeasured ? [] : fitted.noRoom), [unmeasured, fitted.noRoom]);
  const menuOf = (row: T): MenuGroup[] => [
    ...(onOpen ? [{ id: "__open", items: [{ id: "__open", label: "Open", icon: "arrowRight" as const, hint: "Enter" }] }] : []),
    ...(rowMenu?.(row) ?? []),
    ...(copyId ? [{ id: "__copy", items: [{ id: "__copy", label: "Copy id", icon: "copy" as const }] }] : []),
  ];
  const doAction = (row: T, action: string): unknown => {
    if (action === "__open") {
      onOpen?.(row);
    } else if (action === "__copy") {
      try {
        void window.navigator.clipboard.writeText(copyId?.(row) ?? "");
      } catch {
        // No clipboard here: nothing to copy to.
      }
    } else {
      return onRowAction?.(row, action);
    }
    return undefined;
  };
  const reportNoRoom = choice?.reportNoRoom;
  useEffect(() => {
    reportNoRoom?.(noRoom);
  }, [noRoom, reportNoRoom]);
  const visible = columns.filter((column) => shown.includes(column.id));
  const span = visible.length + (selection ? 1 : 0) + (hasMenu ? 1 : 0);

  // The rows that are drawn. A list that is not windowed draws them all.
  const view = windowed ? Math.max(size.height > 0 ? Math.min(size.height, FALLBACK_VIEW) : FALLBACK_VIEW, ROW_HEIGHT * 4) : 0;
  const first = windowed ? Math.max(0, Math.floor(top / ROW_HEIGHT) - OVERSCAN) : 0;
  const last = windowed ? Math.min(rows.length, Math.ceil((top + view) / ROW_HEIGHT) + OVERSCAN + STRIDE) : rows.length;
  const drawn = rows.slice(first, last);

  const rowAt = Math.min(focusAt, Math.max(0, rows.length - 1));
  useEffect(() => {
    if (!wantsFocus.current) {
      return;
    }
    wantsFocus.current = false;
    document.getElementById(`${id}-row-${rowAt}`)?.focus({ preventScroll: !windowed });
  }, [rowAt, id, windowed, first, last]);

  const move = (to: number) => {
    const next = Math.max(0, Math.min(rows.length - 1, to));
    wantsFocus.current = true;
    setFocusAt(next);
    if (windowed && scroller.current) {
      const box = scroller.current;
      const y = next * ROW_HEIGHT;
      if (y < box.scrollTop) {
        box.scrollTop = y;
      } else if (y + ROW_HEIGHT > box.scrollTop + box.clientHeight - HEAD_HEIGHT) {
        box.scrollTop = y + ROW_HEIGHT - box.clientHeight + HEAD_HEIGHT;
      }
      setTop(stepped(box.scrollTop));
    }
  };

  const onRowKey = (event: KeyboardEvent<HTMLTableRowElement>, row: T, index: number) => {
    if (event.target !== event.currentTarget) {
      if (event.key === "Escape" && selection && selection.selected.length > 0) {
        selection.onClear?.();
      } else if ((event.key === "ArrowRight" || event.key === "ArrowLeft") && event.target instanceof HTMLButtonElement) {
        // Along the buttons of the row (a status that says why, the menu) and back to the row.
        const stops = rowStops(event.currentTarget);
        const at = stops.indexOf(event.target);
        if (at >= 0) {
          event.preventDefault();
          (event.key === "ArrowRight" ? stops[at + 1] : at === 0 ? event.currentTarget : stops[at - 1])?.focus();
        }
      }
      return;
    }
    const key = rowKey(row);
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        move(index + 1);
        break;
      case "ArrowUp":
        event.preventDefault();
        move(index - 1);
        break;
      case "ArrowRight":
        rowStops(event.currentTarget)[0]?.focus();
        event.preventDefault();
        break;
      case "Home":
        event.preventDefault();
        move(0);
        break;
      case "End":
        event.preventDefault();
        move(rows.length - 1);
        break;
      case "PageDown":
        event.preventDefault();
        move(index + 10);
        break;
      case "PageUp":
        event.preventDefault();
        move(index - 10);
        break;
      case " ":
        event.preventDefault();
        if (selection && !selection.disabled?.(key)) {
          selection.onToggle(key);
        }
        break;
      case "Enter":
        if (onOpen) {
          event.preventDefault();
          onOpen(row);
        }
        break;
      case "Escape":
        if (selection && selection.selected.length > 0) {
          event.preventDefault();
          selection.onClear?.();
        }
        break;
      default:
    }
  };

  const keys = rows.map(rowKey);
  const allOn = selection !== undefined && keys.length > 0 && keys.every((key) => selection.selected.includes(key));
  const someOn = selection !== undefined && keys.some((key) => selection.selected.includes(key));
  const headRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (headRef.current) {
      headRef.current.indeterminate = someOn && !allOn;
    }
  }, [someOn, allOn]);

  const body = props.loading ? (
    Array.from({ length: SKELETON_ROWS }, (_, row) => (
      <tr key={row} className={css.row} aria-hidden="true">
        {selection ? <td className={css.cell} data-pick aria-hidden="true" /> : null}
        {visible.map((column, index) => (
          <td key={column.id} className={css.cell} data-align={column.align} aria-hidden="true">
            <span className={`${loading.bar} ${css.bar}`} data-wide={(row + index) % 3 === 0 || undefined} />
          </td>
        ))}
        {hasMenu ? <td className={css.cell} data-menu aria-hidden="true" /> : null}
      </tr>
    ))
  ) : rows.length === 0 ? (
    <tr>
      <td className={css.emptyCell} colSpan={span}>
        {props.empty}
      </td>
    </tr>
  ) : (
    <>
      {first > 0 ? <tr aria-hidden="true" style={{ height: first * ROW_HEIGHT }} /> : null}
      {drawn.map((row, offset) => {
        const index = first + offset;
        const key = rowKey(row);
        const picked = selection?.selected.includes(key) ?? false;
        const focused = index === rowAt;
        // The row is the one tab stop of the table. What is in it (the name, a chip, a box) is reached with Enter,
        // Space and the arrow keys; only the row's menu joins the tab order, and only while the row has the focus.
        const context: CellContext = { tab: -1, index };
        return (
          <tr
            key={key}
            id={`${id}-row-${index}`}
            className={css.row}
            tabIndex={focused ? 0 : -1}
            aria-selected={selection ? picked : undefined}
            aria-rowindex={index + 2}
            data-selected={picked || undefined}
            data-fresh={fresh?.(row) || undefined}
            data-heading={props.heading?.(row) || undefined}
            aria-current={props.current === key ? "true" : undefined}
            data-current={props.current === key || undefined}
            data-press={onOpen ? true : undefined}
            onFocus={(event) => {
              if (event.target === event.currentTarget) {
                setFocusAt(index);
              }
            }}
            onKeyDown={(event) => onRowKey(event, row, index)}
            onDoubleClick={onOpen ? () => onOpen(row) : undefined}
          >
            {selection ? (
              <td className={css.cell} data-pick>
                <label className={css.pick}>
                  <input
                    type="checkbox"
                    className={css.box}
                    aria-label={selection.rowLabel(key)}
                    checked={picked}
                    disabled={selection.disabled?.(key) ?? false}
                    tabIndex={-1}
                    onChange={() => selection.onToggle(key)}
                  />
                </label>
              </td>
            ) : null}
            {visible.map((column) => {
              const content = column.render(row, context);
              const title = column.title?.(row);
              return column.primary ? (
                <th key={column.id} scope="row" className={css.cell} data-align={column.align} data-primary title={title}>
                  {content}
                  {props.openLabel ? <span className={css.hidden}>{`. ${props.openLabel(row)}`}</span> : null}
                </th>
              ) : (
                <td key={column.id} className={css.cell} data-align={column.align} title={title}>
                  {content}
                </td>
              );
            })}
            {hasMenu ? (
              <td className={css.cell} data-menu>
                {menuOf(row).some((group) => group.items.length > 0) ? (
                  <RowMenu
                    label={`Actions of ${key}`}
                    groups={menuOf(row)}
                    tab={focused ? 0 : -1}
                    onPick={(action) => doAction(row, action)}
                    busy={props.busyRow?.(row)}
                    defaultOpen={props.menuOpenRow === key}
                  />
                ) : null}
              </td>
            ) : null}
          </tr>
        );
      })}
      {last < rows.length ? <tr aria-hidden="true" style={{ height: (rows.length - last) * ROW_HEIGHT }} /> : null}
    </>
  );

  return (
    <div className={css.frame} ref={frame} data-windowed={windowed || undefined}>
      {props.banner ? <div className={css.banner}>{props.banner}</div> : null}
      <div
        ref={scroller}
        className={css.scroller}
        data-windowed={windowed || undefined}
        {...(windowed ? { tabIndex: 0, role: "region", "aria-label": label } : {})}
        onScroll={windowed ? (event) => setTop(stepped(event.currentTarget.scrollTop)) : undefined}
      >
        <table className={css.table} aria-label={label} aria-rowcount={rows.length + 1} aria-busy={props.loading || undefined}>
          <colgroup>
            {selection ? <col style={{ width: PICK_WIDTH }} /> : null}
            {visible.map((column) => (
              <col key={column.id} style={column.width ? { width: column.width } : undefined} />
            ))}
            {hasMenu ? <col style={{ width: MENU_WIDTH }} /> : null}
          </colgroup>
          <thead>
            <tr aria-rowindex={1}>
              {selection ? (
                <th scope="col" className={css.head} data-pick>
                  {selection.onToggleAll ? (
                    <label className={css.pick}>
                      <input
                        ref={headRef}
                        type="checkbox"
                        className={css.box}
                        aria-label={t("Select every row of this page")}
                        checked={allOn}
                        disabled={keys.length === 0}
                        onChange={() => selection.onToggleAll?.(keys, !allOn)}
                      />
                    </label>
                  ) : (
                    <span className={css.hidden}>{t("Select")}</span>
                  )}
                </th>
              ) : null}
              {visible.map((column) => {
                const sorted = sort?.key === column.id;
                const name = column.label;
                return (
                  <th
                    key={column.id}
                    scope="col"
                    className={css.head}
                    data-align={column.align}
                    aria-sort={column.sortable ? (sorted ? (sort?.asc ? "ascending" : "descending") : "none") : undefined}
                    title={column.hint}
                  >
                    {column.sortable && sort ? (
                      <button type="button" className={css.sort} onClick={() => sort.onSort(column.id)}>
                        <span className={css.sortText}>{name}</span>
                        {sorted ? <Icon name={sort.asc ? "arrowUp" : "arrowDown"} size={14} /> : null}
                      </button>
                    ) : (
                      <span className={css.headText}>{name}</span>
                    )}
                  </th>
                );
              })}
              {hasMenu ? (
                <th scope="col" className={css.head} data-menu>
                  <span className={css.hidden}>{t("Actions")}</span>
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>{body}</tbody>
        </table>
      </div>
      {props.slow && props.loading ? (
        <div className={css.slowRow} role="status">
          <span className={loading.slow}>
            <span className={loading.slowDot} aria-hidden="true" />
            {t("Still working...")}
          </span>
        </div>
      ) : null}
      {footer ? <Footer footer={footer} shown={rows.length} windowed={windowed} /> : null}
    </div>
  );
}

function Footer({ footer, shown, windowed }: { footer: DataFooter; shown: number; windowed: boolean }) {
  const t = useT();
  const { page, pageSize, total, pageSizes, onPage, onPageSize } = footer;
  // A page size of 0 is "All": one page of every row, drawn by windows when there are many.
  const all = pageSize === 0;
  const paged = page !== undefined && pageSize !== undefined && !windowed && !all;
  const from = paged ? (page - 1) * pageSize + 1 : 1;
  const to = paged ? from + shown - 1 : shown;
  const pages = paged ? Math.max(1, Math.ceil(total / pageSize)) : 1;
  const count = new Intl.NumberFormat("en-US");
  const text = total === 0 ? "No rows" : paged ? `Rows ${count.format(from)} to ${count.format(to)} of ${count.format(total)}` : total === 1 ? "1 row" : `${count.format(total)} rows`;
  return (
    <div className={css.footer} role="group" aria-label={t("Pages")}>
      <span className={css.count} aria-live="polite">
        {text}
      </span>
      <span className={css.pager}>
        {(paged || all || windowed) && onPageSize && pageSizes ? (
          <Menu
            label={t("Rows per page")}
            text={all ? "All rows" : `${pageSize} per page`}
            look="ghost"
            side="top"
            align="end"
            groups={[{ id: "sizes", items: pageSizes.map((size) => ({ id: String(size), label: size === 0 ? "All" : String(size), checked: size === pageSize })) }]}
            onPick={(value) => onPageSize(Number(value))}
          />
        ) : null}
        {paged && onPage ? (
          <>
            <Button label="Previous" variant="ghost" size="sm" disabled={page <= 1} onPress={() => onPage(page - 1)} context="page" />
            <Button label="Next" variant="ghost" size="sm" disabled={page >= pages} onPress={() => onPage(page + 1)} context="page" />
          </>
        ) : null}
      </span>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ cell parts

/** The content of a cell that holds a few small things (a name, a chip): one line that never wraps. */
export function CellLine({ children }: { children: ReactNode }) {
  return <span className={css.line}>{children}</span>;
}

/** One line of text cut with an ellipsis. */
export function CellText({ children, tone, mono, code, strong, number, icon }: { children: ReactNode; tone?: "muted" | "success" | "danger" | "warning" | undefined; mono?: boolean | undefined; /** A command or a path: monospaced, never translated, its whole text said on hover. */ code?: boolean | undefined; strong?: boolean | undefined; number?: boolean | undefined; icon?: IconName | undefined }) {
  return (
    <span className={css.text} data-tone={tone} data-mono={mono || code || undefined} translate={code ? "no" : undefined} title={code && typeof children === "string" ? children : undefined} data-strong={strong || undefined} data-number={number || undefined} data-icon={icon ? true : undefined}>
      {icon ? <Icon name={icon} size={14} /> : null}
      {icon ? <span className={css.iconText}>{children}</span> : children}
    </span>
  );
}

/** A small button in a cell: the row's own action ("Add connection"). Its name is the label and the row's name read after it.
 * Like a name it is a tab stop only when the row has the focus (`tab`), and the arrow keys reach it. */
export function CellButton({ label, context, icon, onPress, tab = -1, disabled, popup }: { label: string; /** What it is about, read after the label. */ context?: string | undefined; icon?: IconName | undefined; onPress: () => void; tab?: 0 | -1 | undefined; disabled?: boolean | undefined; /** It opens a dialog: said before it is pressed. */ popup?: "dialog" | undefined }) {
  return (
    <button type="button" className={css.cellButton} tabIndex={tab} disabled={disabled} aria-label={context ? `${label} ${context}` : undefined} aria-haspopup={popup} onClick={onPress}>
      {icon ? <Icon name={icon} size={14} /> : null}
      <span className={css.cellButtonText}>{label}</span>
    </button>
  );
}

/** The name of a row: a plain strong link, underlined only on hover and focus. It is not a tab stop of its own: the
 * row is, and Enter on it opens the row. */
export function CellLink({ children, onPress, mono, keep, label, tab = -1 }: { children: ReactNode; onPress: () => void; mono?: boolean | undefined; /** The name keeps its room (most of it) when text stands beside it, which gives way first. */ keep?: boolean | undefined; label?: string | undefined; tab?: 0 | -1 | undefined }) {
  return (
    <button type="button" className={css.link} data-mono={mono || undefined} data-keep={keep || undefined} tabIndex={tab} aria-label={label} onClick={onPress}>
      {children}
    </button>
  );
}
