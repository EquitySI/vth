import { useRef, useState, type CSSProperties, type HTMLAttributes, type PointerEvent } from "react";
import { useT } from "../../i18n";
import css from "./heatgrid.module.css";
import { stepCell, useTapAway, type GridCell } from "./scrub";

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

// A square table of numbers between -1 and 1, tinted by their size: the correlations of several series. The
// number is in every cell, so the tint only helps the eye (WCAG 1.4.1). Blue leans with the series, amber
// against it; the diagonal is the series with itself and is not tinted. It scrolls inside itself, with its
// row and column names kept in view, and takes the keyboard focus so the scrolling works without a mouse.
// Pointing at a cell, or the arrow keys, reads its pair out under the grid.

export interface HeatGridProps {
  /** The grid's name for screen readers: "Correlation of the pool". */
  label: string;
  /** The series, in the order of the rows and of the columns. */
  names: readonly string[];
  /** values[row][column], from -1 to 1; null where the series does not vary. */
  values: readonly (readonly (number | null)[])[];
  /** The text of a cell: "0.42". */
  format: (value: number) => string;
  /** Show this many rows and scroll the rest inside the grid. */
  visibleRows?: number | undefined;
  /** The cell read out before anyone points at the grid. */
  defaultCell?: GridCell | undefined;
  /** What an empty cell says, and why, when "n/a, one of them does not vary" is not the reason. */
  missing?: { text: string; reason: (row: number, column: number) => string } | undefined;
  /** A pair to look at: its note marks the cell (a sign and a dashed frame) and is read out with it. */
  flag?: ((row: number, column: number) => string | undefined) | undefined;
  /** Narrower cells, for a grid of many series. */
  compact?: boolean | undefined;
}

/** The strongest tint, in percent of the colour mixed into the surface: text stays readable on it. */
const STRONGEST = 42;

function sign(value: number | null, self: boolean): "self" | "none" | "with" | "against" | "flat" {
  if (self) {
    return "self";
  }
  if (value === null) {
    return "none";
  }
  return value > 0.005 ? "with" : value < -0.005 ? "against" : "flat";
}

/** The tint of a cell: a share of the status colour mixed into the surface, more for a stronger correlation. */
function tint(kind: "with" | "against" | "other", strength: number): CSSProperties | undefined {
  if (kind === "other") {
    return undefined;
  }
  const fill = kind === "with" ? "--color-status-info-fill" : "--color-status-warning-fill";
  return { background: `color-mix(in srgb, var(${fill}) ${strength.toFixed(1)}%, var(--color-bg-surface))` };
}

/** The cell under the pointer, from the data attributes of the table cell. */
function cellUnder(target: EventTarget): GridCell | null {
  const cell = target instanceof Element ? target.closest<HTMLElement>("td[data-row]") : null;
  return cell ? { row: Number(cell.dataset.row), column: Number(cell.dataset.column) } : null;
}

export function HeatGrid({ label, names, values, format, visibleRows, defaultCell, missing, flag, compact }: HeatGridProps) {
  const [picked, setPicked] = useState<GridCell | null>(defaultCell ?? null);
  const cell = picked && picked.row < names.length && picked.column < names.length ? picked : null;
  const area = useTapAway(cell !== null, () => setPicked(null));
  const table = useRef<HTMLTableElement>(null);
  const t = useT();
  const textOf = (row: number, column: number) => {
    const value = values[row]?.[column] ?? null;
    return value === null ? (missing?.text ?? "n/a") : format(value);
  };
  const reading = (at: GridCell) => {
    const pair = at.row === at.column ? t("{} with itself", names[at.row] ?? "") : t("{} and {}", names[at.row] ?? "", names[at.column] ?? "");
    const value = values[at.row]?.[at.column] ?? null;
    const none = missing ? `${t(missing.text)}, ${t(missing.reason(at.row, at.column))}` : t("no value, one of them does not vary");
    const note = flag?.(at.row, at.column);
    return `${pair}: ${value === null ? none : format(value)}${note ? `. ${t(note)}` : ""}`;
  };
  const point = (event: PointerEvent) => {
    const at = cellUnder(event.target);
    if (at) {
      setPicked(at);
    }
  };
  const handlers: HTMLAttributes<HTMLDivElement> = {
    onPointerDown: point,
    onPointerMove: point,
    onPointerLeave: (event) => {
      if (event.pointerType === "mouse") {
        setPicked(null);
      }
    },
    onKeyDown: (event) => {
      const next = stepCell(event.key, cell, names.length);
      if (next === undefined) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      setPicked(next);
      if (next) {
        table.current?.querySelector(`td[data-row="${next.row}"][data-column="${next.column}"]`)?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
      }
    },
    onBlur: () => setPicked(null),
  };
  return (
    <div ref={area} className={css.wrap}>
      <div
        className={css.view}
        role="region"
        aria-label={label}
        {...scrollable}
        {...handlers}
        style={visibleRows ? { maxHeight: `calc(var(--target-row) * ${visibleRows + 1})` } : undefined}
      >
        <table ref={table} className={css.table} data-compact={compact || undefined}>
          <caption className={css.hidden}>{label}</caption>
          <thead>
            <tr>
              <th scope="col" className={css.corner}>
                <span className={css.hidden}>Alpha</span>
              </th>
              {names.map((name, column) => (
                <th key={`${column}:${name}`} scope="col" className={css.columnHead} data-lit={cell?.column === column || undefined}>
                  <span aria-hidden="true">{column + 1}</span>
                  <span className={css.hidden}>{name}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {names.map((name, row) => (
              <tr key={`${row}:${name}`}>
                <th scope="row" className={css.rowHead} aria-label={name} data-lit={cell?.row === row || undefined}>
                  <span className={css.rowInner}>
                    <span className={css.index} aria-hidden="true">
                      {row + 1}
                    </span>
                    <span className={css.name}>{name}</span>
                  </span>
                </th>
                {names.map((other, column) => {
                  const value = values[row]?.[column] ?? null;
                  const kind = sign(value, row === column);
                  const strength = value === null ? 0 : Math.min(1, Math.abs(value)) * STRONGEST;
                  const flagged = flag?.(row, column) !== undefined;
                  return (
                    <td
                      key={`${column}:${other}`}
                      className={css.cell}
                      data-kind={kind}
                      data-flagged={flagged || undefined}
                      data-row={row}
                      data-column={column}
                      data-picked={(cell?.row === row && cell.column === column) || undefined}
                      style={tint(kind === "with" || kind === "against" ? kind : "other", strength)}
                    >
                      {textOf(row, column)}
                      {flagged ? (
                        <>
                          <span className={css.flag} aria-hidden="true">
                            {" ≠"}
                          </span>
                          <span className={css.hidden}> unstable</span>
                        </>
                      ) : null}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className={css.readout}>
        <span aria-live="polite">{cell ? reading(cell) : ""}</span>
        {cell ? null : <span className={css.rest}>Point at a cell, or use the arrow keys, to read a pair.</span>}
      </p>
    </div>
  );
}
