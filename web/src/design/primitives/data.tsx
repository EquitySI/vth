import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { useT } from "../../i18n";
import { Checkbox } from "./controls";
import css from "./data.module.css";
import { useDevice } from "./device";
import { HintButton } from "./hint";
import { Icon } from "./icons";
import { FigureBar } from "./loading";
import { pointerTime } from "./pointer";
import { indexAtShare, nearestIndex, onOrBefore, useScrub, type Scrub } from "./scrub";
import { Text, type Tone } from "./text";

export interface Column<T> {
  key: string;
  header: string;
  cell: (row: T) => ReactNode;
  align?: "start" | "end" | undefined;
  /** The cell that opens the row (a button when the table has `onOpen`) and titles the card on a narrow screen. */
  primary?: boolean | undefined;
  /** Left out of the card a row becomes on a narrow screen. */
  optional?: boolean | undefined;
  /** The column can be sorted. */
  sortable?: boolean | undefined;
  /** Left out where the rest must fit. "wide": of a table 640 to 999 px wide (a tablet, a split pane). "full": of one
   * 640 to 1,199 px wide (a full page beside the sidebar). */
  hideBelow?: "wide" | "full" | undefined;
  /** A name or an id: not broken inside while it is shorter than 34 characters. In a card narrower than 280 px
   * it takes a line of its own. */
  keep?: boolean | undefined;
  /** A sentence: it takes the whole width of the card a row becomes on a narrow screen. */
  wide?: boolean | undefined;
  /** What the column means: its header explains it on hover, focus and tap. */
  hint?: string | undefined;
  /** A line of figures that is its own label: the whole width of the card, with no column name before it. */
  line?: boolean | undefined;
  /** The share of the table's width, in percent. When any column has one the layout is fixed, so the tables of
   * a list that is split in groups put their columns at the same places; a column without a share takes the rest. */
  share?: number | undefined;
}

export interface TableProps<T> {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  columns: Column<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  onOpen?: ((row: T) => void) | undefined;
  openLabel?: ((row: T) => string) | undefined;
  /** A press anywhere on the row opens it, except on a control inside it (a button, a link, a menu). The row has no
   * name or focus of its own: the screen puts a link in the primary cell, which is what a keyboard and a screen reader use. */
  onRowPress?: ((row: T) => void) | undefined;
  selection?: {
    selected: readonly string[];
    onToggle: (key: string) => void;
    rowLabel: (row: T) => string;
    limit?: number;
    /** A row that cannot be picked: its checkbox is off (the screen says why, in words). */
    disabled?: (row: T) => boolean;
    /** The whole row, or the whole card on a narrow container, toggles its checkbox: a select mode. */
    fillRow?: boolean;
  };
  /** Rows that just changed: tinted, and the screen says so in words as well. */
  highlight?: ((row: T) => boolean) | undefined;
  sort?: { key: string; asc: boolean; onSort: (key: string) => void };
  /** Muted rows: a disabled bot, a revoked device. */
  muted?: ((row: T) => boolean) | undefined;
  dense?: boolean | undefined;
}

const scrollable = { tabIndex: 0 } as const;

/** A press on the row itself or on its text; a press on a control, a link, a field or an open menu is that control's own. */
function pressRow(event: MouseEvent<HTMLTableRowElement>, open: () => void) {
  const target = event.target instanceof Element ? event.target : null;
  if (target?.closest("button, a, input, select, textarea, label, [role='menu'], [role='menuitem']")) {
    return;
  }
  if (window.getSelection()?.toString()) {
    return;
  }
  open();
}

/** Whether the table fits its box. A table that fits does not scroll, so its header can stick to the page;
 * one that does not scrolls sideways, and the box takes the focus so the keyboard can scroll it. */
function useFits() {
  const box = useRef<HTMLDivElement>(null);
  const [fits, setFits] = useState(true);
  useEffect(() => {
    const element = box.current;
    const table = element?.firstElementChild;
    if (!element || !(table instanceof HTMLElement) || typeof ResizeObserver === "undefined") {
      return undefined;
    }
    const observer = new ResizeObserver(() => setFits(table.offsetWidth <= element.clientWidth));
    observer.observe(element);
    observer.observe(table);
    return () => observer.disconnect();
  }, []);
  return { box, fits };
}

/** A column's name: a button when the column sorts, and an explanation when it has one. */
function HeaderContent<T>({ column, sort }: { column: Column<T>; sort: TableProps<T>["sort"] }) {
  const sorts = column.sortable === true && sort !== undefined;
  const content = (
    <>
      {column.header}
      {sorts && sort.key === column.key ? <Icon name={sort.asc ? "arrowUp" : "arrowDown"} size={14} /> : null}
    </>
  );
  if (column.hint !== undefined) {
    return (
      <HintButton lines={[column.hint]} className={css.sortButton} onPress={sorts ? () => sort.onSort(column.key) : undefined}>
        {content}
      </HintButton>
    );
  }
  return sorts ? (
    <button type="button" className={css.sortButton} onClick={() => sort.onSort(column.key)}>
      {content}
    </button>
  ) : (
    <>{column.header}</>
  );
}

/** A data table on a wide container; on a narrow one every row becomes a card (the primary cell as its title). */
export function Table<T>(props: TableProps<T>) {
  const { label, columns, rows, rowKey, onOpen, onRowPress, selection, highlight, sort, muted, dense = false } = props;
  const { platform } = useDevice();
  const { box, fits } = useFits();
  return (
    <div className={css.tableWrap}>
      <div ref={box} className={css.scroll} role="region" aria-label={label} data-fits={fits || undefined} {...(fits ? {} : scrollable)}>
        <table className={css.table} data-dense={dense || undefined} data-fixed={columns.some((column) => column.share !== undefined) || undefined} data-touch={platform === "app" || undefined}>
          <caption className={css.caption}>{label}</caption>
          <thead>
            <tr>
              {selection ? (
                <th scope="col" className={`${css.head} ${css.selectCell}`}>
                  <span className={css.visuallyHidden}>Select</span>
                </th>
              ) : null}
              {columns.map((column) => (
                <th
                  key={column.key}
                  scope="col"
                  className={css.head}
                  data-align={column.align}
                  data-optional={column.optional || undefined}
                  data-hide={column.hideBelow}
                  style={column.share === undefined ? undefined : { width: `${column.share}%` }}
                  aria-sort={sort?.key === column.key ? (sort.asc ? "ascending" : "descending") : undefined}
                >
                  <HeaderContent column={column} sort={sort} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const key = rowKey(row);
              const checked = selection?.selected.includes(key) ?? false;
              const full = selection?.limit !== undefined && selection.selected.length >= selection.limit;
              return (
                <tr
                  key={key}
                  className={css.row}
                  data-highlight={highlight?.(row) || undefined}
                  data-selected={checked || undefined}
                  data-muted={muted?.(row) || undefined}
                  data-pick={selection?.fillRow || undefined}
                  data-press={onRowPress ? true : undefined}
                  onClick={onRowPress ? (event) => pressRow(event, () => onRowPress(row)) : undefined}
                >
                  {selection ? (
                    <td className={css.selectCell} data-select>
                      <Checkbox
                        label={selection.rowLabel(row)}
                        hideLabel
                        checked={checked}
                        disabled={!checked && (full || (selection.disabled?.(row) ?? false))}
                        fillRow={selection.fillRow === true}
                        onChange={() => selection.onToggle(key)}
                      />
                    </td>
                  ) : null}
                  {columns.map((column) => (
                    <td
                      key={column.key}
                      className={css.cell}
                      data-label={column.header}
                      data-align={column.align}
                      data-primary={column.primary || undefined}
                      data-optional={column.optional || undefined}
                      data-hide={column.hideBelow}
                      data-keep={column.keep || undefined}
                      data-wide={column.wide || column.line || undefined}
                      data-line={column.line || undefined}
                    >
                      {column.primary && onOpen ? (
                        <button type="button" className={css.openButton} onClick={() => onOpen(row)}>
                          {column.cell(row)}
                          {props.openLabel ? <span className={css.visuallyHidden}>{`. ${props.openLabel(row)}`}</span> : null}
                        </button>
                      ) : (
                        column.cell(row)
                      )}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export interface KeyValueProps {
  /** `wide`: a long unbroken value (a fingerprint) takes two columns of "auto" on the PC rather than break mid-group. */
  items: { label: string; value: ReactNode; mono?: boolean; wide?: boolean }[];
  /** 1: a row per pair, label beside value (under it when there is no room). "line": every pair on one
   * wrapping line, and a grid of rows on the app. "auto": as many 220 px columns as the container
   * holds, label over value. "fit": the same, but the pairs share out the whole width, so a few facts stay on one
   * row (an account's head on the PC). */
  columns?: 1 | "auto" | "fit" | "line" | undefined;
}

/** Labels and values: a definition list. */
export function KeyValue({ items, columns = "auto" }: KeyValueProps) {
  const { platform } = useDevice();
  return (
    <dl className={css.keyValue} data-columns={columns} data-platform={platform}>
      {items.map((item) => (
        <div key={item.label} className={css.pair} data-wide={item.wide || undefined}>
          <dt className={css.term}>{item.label}</dt>
          <dd className={css.definition} data-mono={item.mono || undefined}>
            {item.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export interface StatProps {
  label: string;
  value: string;
  /** A change or a comparison under the value. */
  note?: string | undefined;
  tone?: Tone | undefined;
  /** What the number is for; read after the value. */
  hint?: string | undefined;
  trailing?: ReactNode | undefined;
  /** The number is being worked out: a placeholder stands in its place. */
  loading?: boolean | undefined;
}

/** A number the screen leads with. The value is text, formatted by the screen. */
export function Stat({ label, value, note, tone = "default", hint, trailing, loading = false }: StatProps) {
  return (
    <div className={css.stat}>
      <div className={css.statHead}>
        <span className={css.statLabel}>{label}</span>
        {trailing}
      </div>
      <span className={css.statValue} data-tone={tone}>
        {loading ? <FigureBar /> : value}
      </span>
      {note ? <Text size="sm" tone="muted" variant="number">{note}</Text> : null}
      {hint ? <Text size="sm" tone="muted">{hint}</Text> : null}
    </div>
  );
}

const EMPTY_VALUE = "-";

export type SeriesColor = "s1" | "s2" | "s3" | "s4" | "s5" | "s6" | "accent" | "good" | "bad" | "muted";

/** The pattern of a line, so two lines differ by more than their colour (WCAG 1.4.1). */
export type LineDash = "solid" | "dash" | "dot" | "dashdot" | "long" | "fine";

export const DASH_ARRAY: Record<LineDash, string | undefined> = {
  solid: undefined,
  dash: "6 4",
  dot: "1.5 4",
  dashdot: "9 4 1.5 4",
  long: "14 5",
  fine: "3 3",
};

export interface ChartSeries {
  id: string;
  label: string;
  color: SeriesColor;
  /** `t` in ms since the epoch; a `null` value breaks the line. */
  points: ChartPoint[];
  fill?: boolean | undefined;
  dashed?: boolean | undefined;
  /** A named pattern; it wins over `dashed`. */
  dash?: LineDash | undefined;
  /** Why the series has no value at a time it has no point for; "no bar" if not given. */
  missing?: string | undefined;
}

export interface ChartPoint {
  t: number;
  v: number | null;
  /** A thinned series: the time of the last bar this point stands for (`t` is the first). */
  last?: number | undefined;
  /** A thinned series: how many bars the point stands for. */
  bars?: number | undefined;
  /** Why `v` is null, when that is known. */
  reason?: string | undefined;
}

export interface LineChartProps {
  /** What the chart says in words, for screen readers: the start, the end and the extremes. */
  label: string;
  series: ChartSeries[];
  yFormat: (value: number) => string;
  xFormat: (t: number) => string;
  height?: number | undefined;
  /** A reference line (zero, the start equity). */
  baseline?: number | undefined;
  legend?: boolean | undefined;
  /** Pin the value axis (a drawdown chart is 0 and below). */
  domain?: { min?: number; max?: number } | undefined;
  /** What is drawn, in a word or two ("Equity"): names the control that reads its values. */
  name?: string | undefined;
  /** A value with its unit, for the readout; the axis format when not given. */
  valueFormat?: ((value: number) => string) | undefined;
  /** The x label of a picked point of an axis that is not time; the axis format when not given. A time axis
   * writes the local and the UTC time itself (Spec 16 section 17.4). */
  pointFormat?: ((t: number) => string) | undefined;
  /** What `t` is. Left out, it is time when it reads as milliseconds since the epoch. */
  xKind?: "time" | "value" | undefined;
  /** The point shown before anyone points at the chart, as a share along the x axis: 0 first, 1 last. */
  defaultPoint?: number | undefined;
  /** Times marked with a thin vertical line (the fold starts of a walk-forward). The chart's `label` or a note
   * beside it says what they are. */
  marks?: readonly number[] | undefined;
  /** A further figure of the picked time that is not a line of the chart (the premium beside a basis in points): its
   * name, and its words at a time, or null where there is none. */
  extra?: { label: string; at: (t: number) => string | null } | undefined;
}

export const colorVar: Record<SeriesColor, string> = {
  s1: "var(--color-chart-s1)",
  s2: "var(--color-chart-s2)",
  s3: "var(--color-chart-s3)",
  s4: "var(--color-chart-s4)",
  s5: "var(--color-chart-s5)",
  s6: "var(--color-chart-s6)",
  accent: "var(--color-status-info-fill)",
  good: "var(--color-status-success-fill)",
  bad: "var(--color-status-danger-fill)",
  muted: "var(--color-text-muted)",
};

interface Scale {
  t0: number;
  t1: number;
  v0: number;
  v1: number;
}

function scaleOf(series: ChartSeries[], domain: LineChartProps["domain"], baseline: number | undefined): Scale {
  const times = series.flatMap((s) => s.points.map((p) => p.t));
  const values = series.flatMap((s) => s.points.flatMap((p) => (p.v === null ? [] : [p.v])));
  if (baseline !== undefined) {
    values.push(baseline);
  }
  const t0 = Math.min(...times);
  const t1 = Math.max(...times);
  let low = Math.min(...values);
  let high = Math.max(...values);
  if (low === high) {
    const pad = low === 0 ? 1 : Math.abs(low) * 0.01;
    low -= pad;
    high += pad;
  }
  const pad = (high - low) * 0.06;
  return {
    t0,
    t1: t1 === t0 ? t0 + 1 : t1,
    v0: domain?.min ?? low - pad,
    v1: domain?.max ?? high + pad,
  };
}

function path(points: ChartSeries["points"], scale: Scale, close: boolean, floor: number): string {
  const x = (t: number) => ((t - scale.t0) / (scale.t1 - scale.t0)) * 100;
  const y = (v: number) => 100 - ((v - scale.v0) / (scale.v1 - scale.v0)) * 100;
  const segments: { t: number; v: number }[][] = [[]];
  for (const point of points) {
    if (point.v === null) {
      segments.push([]);
    } else {
      segments[segments.length - 1]?.push({ t: point.t, v: point.v });
    }
  }
  return segments
    .filter((segment) => segment.length > 0)
    .map((segment) => {
      const line = segment.map((p, index) => `${index === 0 ? "M" : "L"}${x(p.t).toFixed(2)} ${y(p.v).toFixed(2)}`).join(" ");
      if (!close) {
        return line;
      }
      const first = segment[0];
      const last = segment[segment.length - 1];
      return `${line} L${x(last?.t ?? 0).toFixed(2)} ${y(floor).toFixed(2)} L${x(first?.t ?? 0).toFixed(2)} ${y(floor).toFixed(2)} Z`;
    })
    .join(" ");
}

/** The control that lies over a plot: a mouse, a held finger or the arrow keys pick a point. A screen reader
 * hears where it is from the control and the values from the live region beside it. */
export function ScrubControl(props: Pick<Scrub, "index" | "handlers" | "control"> & { name: string; count: number; valueText: string }) {
  const { index, handlers, control, name, count, valueText } = props;
  return (
    <div
      ref={control}
      className={css.scrub}
      role="slider"
      tabIndex={0}
      aria-label={name}
      aria-valuemin={1}
      aria-valuemax={Math.max(1, count)}
      aria-valuenow={(index ?? count - 1) + 1}
      aria-valuetext={valueText}
      {...handlers}
    />
  );
}

export const NOTHING_PICKED = "No point picked. Use the arrow keys.";

/** What one series says at a picked time: the point on or before it, inside the series' own span. */
export function readingAt(series: Pick<ChartSeries, "points" | "missing">, t: number): { point: ChartPoint | undefined; reason: string | null } {
  const { points } = series;
  const first = points[0];
  const end = points[points.length - 1];
  const inside = first !== undefined && end !== undefined && t >= first.t && t <= (end.last ?? end.t);
  const point = inside ? points[onOrBefore(points, t)] : undefined;
  const reason = point && point.v !== null ? null : (point?.reason ?? series.missing ?? "no bar");
  return { point, reason };
}

/** A line chart on a time axis, drawn from tokens. The plot is an SVG that stretches; the axis text is
 * ordinary text, so it stays sharp at every width. Pointing at it, or the arrow keys, reads one point. */
export function LineChart(props: LineChartProps) {
  const { label, series, yFormat, xFormat, height = 220, baseline, legend = false, domain } = props;
  const t = useT();
  const scale = scaleOf(series, domain, baseline);
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((share) => scale.v0 + (scale.v1 - scale.v0) * share);
  const xTicks = [0, 0.5, 1].map((share) => scale.t0 + (scale.t1 - scale.t0) * share);
  const floor = baseline ?? scale.v0;
  const y = (v: number) => 100 - ((v - scale.v0) / (scale.v1 - scale.v0)) * 100;

  const times = [...new Set(series.flatMap((s) => s.points.map((p) => p.t)))].sort((a, b) => a - b);
  const { area, index, handlers, control } = useScrub(times.length, (share) => nearestIndex(times, scale.t0 + share * (scale.t1 - scale.t0)), props.defaultPoint);
  const valueFormat = props.valueFormat ?? yFormat;
  const picked = index === null ? undefined : times[index];
  const onTime = (props.xKind ?? ((times[0] ?? 0) > 1e10 ? "time" : "value")) === "time";
  const headOf = (t: number): string[] => {
    if (!onTime) {
      return [(props.pointFormat ?? xFormat)(t)];
    }
    // The bucket of the point drawn at this time, when the series is thinned.
    const bucket = series.flatMap((s) => s.points).find((p) => p.t === t && p.bars !== undefined);
    return pointerTime(t, bucket?.last, bucket?.bars);
  };
  const head = picked === undefined ? [] : headOf(picked);
  const readings =
    picked === undefined
      ? []
      : series.map((s) => {
          const { point, reason } = readingAt(s, picked);
          const v = point?.v ?? null;
          return { series: s, v, text: v === null ? EMPTY_VALUE : valueFormat(v), reason };
        });
  const extra = picked === undefined || props.extra === undefined ? null : props.extra.at(picked);
  const x = picked === undefined ? 0 : ((picked - scale.t0) / (scale.t1 - scale.t0)) * 100;
  const heights = readings.flatMap((reading) => (reading.v === null ? [] : [y(reading.v)]));
  // The readout takes the half of the plot the lines are not in.
  const side = heights.reduce((sum, value) => sum + value, 0) < heights.length * 50 ? "bottom" : "top";

  // A chart with nothing to draw has no point to read (Spec 16 section 17.4, states).
  if (times.length === 0) {
    return (
      <figure className={css.chart}>
        <div className={css.nothing} style={{ height }} role="img" aria-label={label}>
          No values to draw
        </div>
      </figure>
    );
  }

  return (
    <figure className={css.chart}>
      <div className={css.plotRow}>
        <div className={css.yAxis} style={{ height }} aria-hidden="true">
          {yTicks.map((v) => (
            <span key={v} className={css.yTick} style={{ top: `${y(v)}%` }}>
              {yFormat(v)}
            </span>
          ))}
        </div>
        <div ref={area} className={css.plot} style={{ height }}>
          <div className={css.picture} role="img" aria-label={label}>
            <svg className={css.svg} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              {yTicks.map((v) => (
                <line key={v} x1="0" x2="100" y1={y(v)} y2={y(v)} className={css.grid} />
              ))}
              {props.marks?.map((t) => {
                const at = ((t - scale.t0) / (scale.t1 - scale.t0)) * 100;
                return at < 0 || at > 100 ? null : <line key={`mark-${t}`} x1={at} x2={at} y1="0" y2="100" className={css.mark} />;
              })}
              {baseline !== undefined ? <line x1="0" x2="100" y1={y(baseline)} y2={y(baseline)} className={css.baseline} /> : null}
              {series.map((s) =>
                s.fill ? (
                  <path key={`${s.id}-fill`} d={path(s.points, scale, true, floor)} className={css.fill} style={{ fill: colorVar[s.color] }} />
                ) : null,
              )}
              {series.map((s) => (
                <path
                  key={s.id}
                  d={path(s.points, scale, false, floor)}
                  className={css.line}
                  data-dashed={(s.dashed && s.dash === undefined) || undefined}
                  style={{ stroke: colorVar[s.color], strokeDasharray: s.dash === undefined ? undefined : DASH_ARRAY[s.dash] }}
                />
              ))}
            </svg>
          </div>
          <ScrubControl
            index={index}
            handlers={handlers}
            control={control}
            count={times.length}
            name={`Values of ${props.name ?? "the chart"}`}
            valueText={picked === undefined ? NOTHING_PICKED : head.join(", ")}
          />
          {picked === undefined ? null : (
            <>
              <span className={css.crosshair} style={{ insetInlineStart: `${x}%` }} aria-hidden="true" />
              {readings.map((reading) =>
                reading.v === null ? null : (
                  <span
                    key={reading.series.id}
                    className={css.marker}
                    style={{ insetInlineStart: `${x}%`, top: `${y(reading.v)}%`, background: colorVar[reading.series.color] }}
                    aria-hidden="true"
                  />
                ),
              )}
              <div className={css.readout} data-side={side} style={{ insetInlineStart: `${x}%`, transform: `translateX(-${x}%)` }} aria-hidden="true">
                {head.map((line) => (
                  <span key={line} className={css.readoutPoint}>
                    {line}
                  </span>
                ))}
                {readings.map((reading) => (
                  <span key={reading.series.id} className={css.readoutRow}>
                    <span className={css.readoutKey} style={{ background: colorVar[reading.series.color] }} />
                    <span className={css.readoutName}>{reading.series.label}</span>
                    <span className={css.readoutValue}>{reading.text}</span>
                    {reading.reason ? <span className={css.readoutPoint}>{reading.reason}</span> : null}
                  </span>
                ))}
                {extra === null ? null : (
                  <span className={css.readoutRow}>
                    <span className={css.readoutName}>{props.extra?.label}</span>
                    <span className={css.readoutValue}>{extra}</span>
                  </span>
                )}
              </div>
            </>
          )}
          <span className={css.visuallyHidden} aria-live="polite">
            {picked === undefined
              ? ""
              : `${head.join(", ")}. ${readings.map((reading) => `${t(reading.series.label)} ${reading.text}${reading.reason ? ` ${t(reading.reason)}` : ""}`).join("; ")}${extra === null || props.extra === undefined ? "" : `; ${t(props.extra.label)} ${extra}`}`}
          </span>
        </div>
      </div>
      <div className={css.xAxis} aria-hidden="true">
        {xTicks.map((t, index) => (
          <span key={t} className={css.xTick} data-position={index === 0 ? "start" : index === xTicks.length - 1 ? "end" : "middle"}>
            {xFormat(t)}
          </span>
        ))}
      </div>
      {legend ? (
        <figcaption className={css.legend}>
          {series.map((s) => (
            <span key={s.id} className={css.legendItem}>
              <span className={css.swatch} data-dashed={s.dashed || undefined} style={{ background: colorVar[s.color] }} aria-hidden="true" />
              {s.label}
            </span>
          ))}
        </figcaption>
      ) : null}
    </figure>
  );
}

export interface SparklineProps {
  /** What the line says in words, for screen readers. */
  label: string;
  values: number[];
  /** A value with its unit: the latest one is written under the line, a picked one in its place. */
  format: (value: number) => string;
  /** The x label of each value, for values that are not at times. */
  pointLabels?: readonly string[] | undefined;
  /** The time of each value, in ms since the epoch: the label writes the local and the UTC time. */
  times?: readonly number[] | undefined;
  tone?: "accent" | "good" | "bad" | undefined;
  /** The point shown before anyone points at the line, as a share along it: 0 first, 1 last. */
  defaultPoint?: number | undefined;
  /** What the line under the plot says while no point is picked; "Latest" and the last value if not given. */
  rest?: string | undefined;
}

/** A small trend line with no axes, for a card; the value under it carries the meaning. */
export function Sparkline({ label, values, format, pointLabels, times, tone = "accent", defaultPoint, rest }: SparklineProps) {
  const { platform } = useDevice();
  const count = values.length;
  const { area, index, handlers, control } = useScrub(count, (share) => indexAtShare(share, count), defaultPoint);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const span = high - low || 1;
  const x = (at: number) => (at / Math.max(1, count - 1)) * 100;
  const y = (v: number) => 100 - ((v - low) / span) * 90 - 5;
  const d = values.map((v, at) => `${at === 0 ? "M" : "L"}${x(at).toFixed(2)} ${y(v).toFixed(2)}`).join(" ");
  const picked = index === null ? undefined : values[index];
  const at = index === null ? undefined : times?.[index];
  const pointLabel = index === null ? "" : at === undefined ? (pointLabels?.[index] ?? `Point ${index + 1} of ${count}`) : pointerTime(at).join(" / ");
  const latest = values[count - 1];
  return (
    <div className={css.spark}>
      <div ref={area} className={css.sparkPlot} data-touch={platform === "app" || undefined}>
        <svg className={css.sparkline} viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={label}>
          <path d={d} className={css.line} style={{ stroke: colorVar[tone] }} />
        </svg>
        {count > 0 ? (
          <ScrubControl
            index={index}
            handlers={handlers}
            control={control}
            count={count}
            name={`Values. ${label}`}
            valueText={picked === undefined ? NOTHING_PICKED : pointLabel}
          />
        ) : null}
        {picked === undefined || index === null ? null : (
          <>
            <span className={css.crosshair} style={{ insetInlineStart: `${x(index)}%` }} aria-hidden="true" />
            <span
              className={css.marker}
              style={{ insetInlineStart: `${x(index)}%`, top: `${y(picked)}%`, background: colorVar[tone] }}
              aria-hidden="true"
            />
          </>
        )}
      </div>
      <span className={css.sparkValue} data-timed={times !== undefined || undefined}>
        {picked === undefined ? (
          (rest ?? (latest === undefined ? "No values yet" : `Latest ${format(latest)}`))
        ) : at === undefined ? (
          `${pointLabel}: ${format(picked)}`
        ) : (
          <>
            <span>{pointLabel}</span>
            <span>{format(picked)}</span>
          </>
        )}
      </span>
      <span className={css.visuallyHidden} aria-live="polite">
        {picked === undefined ? "" : `${pointLabel}. ${format(picked)}`}
      </span>
    </div>
  );
}
