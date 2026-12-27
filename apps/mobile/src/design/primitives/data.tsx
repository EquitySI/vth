import { useMemo, type ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import Svg, { Circle, Line, Path } from "react-native-svg";
import { useT } from "../i18n";
import { app, borderWidth, radius, space, target } from "../tokens/tokens";
import type { ColorTheme } from "../tokens/tokens";
import { Checkbox } from "./controls";
import { HintButton } from "./hint";
import { Icon } from "./icons";
import { FigureBar } from "./loading";
import { pointerTime } from "./pointer";
import { indexAtShare, nearestIndex, onOrBefore, useScrub, type Scrub } from "./scrub";
import { Text, type Tone } from "./text";
import { InkContext, MONO, TABULAR, figureSize, shadow, size as scale, toneColor, useColors, weight as weights } from "./theme";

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
  /** What the column means: its header explains it on a long press. */
  hint?: string | undefined;
  /** A line of figures that is its own label: the whole width of the card, with no column name before it. */
  line?: boolean | undefined;
}

export interface TableProps<T> {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  columns: Column<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  onOpen?: ((row: T) => void) | undefined;
  openLabel?: ((row: T) => string) | undefined;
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

/** A column's name: a button when the column sorts, and an explanation when it has one. */
function Header<T>({ column, sort }: { column: Column<T>; sort: TableProps<T>["sort"] }) {
  const colors = useColors();
  const sorts = column.sortable === true && sort !== undefined;
  const on = sorts && sort.key === column.key;
  const content = (
    <View style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
      <NativeText style={{ color: on ? colors.text.default : colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>{column.header}</NativeText>
      {on ? <Icon name={sort.asc ? "arrowUp" : "arrowDown"} size={14} /> : null}
    </View>
  );
  if (column.hint !== undefined) {
    return (
      <HintButton lines={[column.hint]} onPress={sorts ? () => sort.onSort(column.key) : undefined}>
        {content}
      </HintButton>
    );
  }
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: on }}
      aria-sort={on ? (sort.asc ? "ascending" : "descending") : undefined}
      disabled={!sorts}
      onPress={sorts ? () => sort.onSort(column.key) : undefined}
      style={{ justifyContent: "center", minHeight: target.touch }}
    >
      {content}
    </Pressable>
  );
}

/** A data table: on the phone and the tablet every row is a card, the primary cell its title and the other cells a
 * label and a value; the columns that sort are a row of buttons over the cards. */
export function Table<T>(props: TableProps<T>) {
  const { label, columns, rows, rowKey, onOpen, selection, highlight, sort, muted } = props;
  const colors = useColors();
  const sorting = sort ? columns.filter((column) => column.sortable === true) : [];
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ gap: space[3], minWidth: 0 }}>
      {sorting.length > 0 ? (
        <View accessibilityLabel="Sort" style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[3] }}>
          {sorting.map((column) => (
            <Header key={column.key} column={column} sort={sort} />
          ))}
        </View>
      ) : null}
      {rows.map((row) => {
        const key = rowKey(row);
        const checked = selection?.selected.includes(key) ?? false;
        const full = selection?.limit !== undefined && selection.selected.length >= selection.limit;
        const shown = columns.filter((column) => column.optional !== true);
        const primary = shown.find((column) => column.primary === true);
        const rest = shown.filter((column) => column !== primary);
        const title = primary ? primary.cell(row) : null;
        const titled = typeof title === "string" || typeof title === "number" ? <NativeText numberOfLines={2} style={{ color: colors.text.default, fontSize: app.rowTitle, fontWeight: weights.medium }}>{title}</NativeText> : title;
        return (
          <View
            key={key}
            accessibilityRole="none"
            style={{
              backgroundColor: highlight?.(row) ? colors.status.infoBg : colors.app.card,
              borderColor: checked ? colors.border.focus : "transparent",
              borderRadius: app.cardRadius,
              borderWidth: borderWidth.focus,
              gap: space[2],
              opacity: muted?.(row) ? 0.65 : 1,
              padding: space[4],
            }}
          >
            <View style={{ alignItems: "center", flexDirection: "row", gap: space[3] }}>
              {selection ? (
                <Checkbox
                  label={selection.rowLabel(row)}
                  hideLabel
                  checked={checked}
                  disabled={!checked && (full || (selection.disabled?.(row) ?? false))}
                  fillRow={selection.fillRow === true}
                  onChange={() => selection.onToggle(key)}
                />
              ) : null}
              <View style={{ flex: 1, minWidth: 0 }}>
                {primary && onOpen ? (
                  <Pressable accessibilityRole="button" accessibilityLabel={props.openLabel ? props.openLabel(row) : undefined} onPress={() => onOpen(row)} style={{ minHeight: target.touch, justifyContent: "center" }}>
                    <InkContext.Provider value={colors.text.default}>{titled}</InkContext.Provider>
                  </Pressable>
                ) : (
                  titled
                )}
              </View>
            </View>
            {rest.map((column) => (
              <View
                key={column.key}
                style={{
                  alignItems: column.wide === true || column.line === true ? "stretch" : "flex-start",
                  flexDirection: column.wide === true || column.line === true ? "column" : "row",
                  flexWrap: "wrap",
                  columnGap: space[4],
                  rowGap: space[2],
                  justifyContent: "space-between",
                }}
              >
                {column.line === true ? null : <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{column.header}</NativeText>}
                <View style={{ alignItems: column.align === "end" ? "flex-end" : "flex-start", flexShrink: 1, minWidth: 0 }}>{column.cell(row)}</View>
              </View>
            ))}
          </View>
        );
      })}
    </View>
  );
}

export interface KeyValueProps {
  items: { label: string; value: ReactNode; mono?: boolean }[];
  /** 1: a row per pair, label beside value (under it when there is no room). "line": every pair on one
   * wrapping line, and a grid of rows on the app. "auto": as many 220 px columns as the container
   * holds, label over value. */
  columns?: 1 | "auto" | "line" | undefined;
}

/** Labels and values: a definition list. */
export function KeyValue({ items, columns = "auto" }: KeyValueProps) {
  const colors = useColors();
  const stacked = columns === "auto";
  return (
    <View accessibilityRole="list" style={{ gap: stacked ? space[3] : space[2], minWidth: 0 }}>
      {items.map((item) => (
        <View key={item.label} style={{ alignItems: stacked ? "stretch" : "flex-start", flexDirection: stacked ? "column" : "row", flexWrap: "wrap", gap: stacked ? 2 : space[3], justifyContent: "space-between" }}>
          <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{item.label}</NativeText>
          <View style={{ flexShrink: 1, minWidth: 0 }}>
            {typeof item.value === "string" || typeof item.value === "number" ? (
              <NativeText style={{ color: colors.text.default, fontFamily: item.mono ? MONO : undefined, fontSize: item.mono ? scale.sm : scale.md, textAlign: stacked ? "left" : "right" }}>{item.value}</NativeText>
            ) : (
              item.value
            )}
          </View>
        </View>
      ))}
    </View>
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
  const colors = useColors();
  return (
    <View style={{ gap: 2, minWidth: 0 }}>
      <View style={{ alignItems: "center", flexDirection: "row", gap: space[2], justifyContent: "space-between" }}>
        <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{label}</NativeText>
        {trailing}
      </View>
      {loading ? (
        <FigureBar />
      ) : (
        <NativeText style={{ color: toneColor(colors, tone), fontSize: figureSize(value, scale.xxl), fontWeight: weights.bold, ...TABULAR }}>{value}</NativeText>
      )}
      {note ? <Text size="sm" tone="muted" variant="number">{note}</Text> : null}
      {hint ? <Text size="sm" tone="muted">{hint}</Text> : null}
    </View>
  );
}

const EMPTY_VALUE = "-";

export type SeriesColor = "s1" | "s2" | "s3" | "s4" | "s5" | "s6" | "accent" | "good" | "bad" | "muted";

/** The pattern of a line, so two lines differ by more than their colour (WCAG 1.4.1). */
export type LineDash = "solid" | "dash" | "dot" | "dashdot" | "long" | "fine";

/** The dash pattern of each line, in points: the lengths of a stroke and of a gap, alternately. */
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
}

/** The color of a series, from the theme the app is in. */
export function seriesColor(colors: ColorTheme, color: SeriesColor): string {
  return {
    s1: colors.chart.s1,
    s2: colors.chart.s2,
    s3: colors.chart.s3,
    s4: colors.chart.s4,
    s5: colors.chart.s5,
    s6: colors.chart.s6,
    accent: colors.status.infoFill,
    good: colors.status.successFill,
    bad: colors.status.dangerFill,
    muted: colors.text.muted,
  }[color];
}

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

/** The path of a series in the box of `width` by `height`; a point with no value breaks the line. */
function path(points: ChartSeries["points"], axis: Scale, width: number, height: number, close: boolean, floor: number): string {
  const x = (t: number) => ((t - axis.t0) / (axis.t1 - axis.t0)) * width;
  const y = (v: number) => height - ((v - axis.v0) / (axis.v1 - axis.v0)) * height;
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
      const line = segment.map((p, index) => `${index === 0 ? "M" : "L"}${x(p.t).toFixed(1)} ${y(p.v).toFixed(1)}`).join(" ");
      if (!close) {
        return line;
      }
      const first = segment[0];
      const last = segment[segment.length - 1];
      return `${line} L${x(last?.t ?? 0).toFixed(1)} ${y(floor).toFixed(1)} L${x(first?.t ?? 0).toFixed(1)} ${y(floor).toFixed(1)} Z`;
    })
    .join(" ");
}

/** The control that lies over a plot: a held finger picks a point, and a screen reader's increment and decrement
 * step it. A screen reader hears where it is from the control and the values from the live region beside it. */
export function ScrubControl(props: Pick<Scrub, "index" | "handlers" | "step"> & { name: string; count: number; valueText: string }) {
  const { index, handlers, step, name, count, valueText } = props;
  return (
    <View
      accessible
      accessibilityRole="adjustable"
      accessibilityLabel={name}
      accessibilityValue={{ min: 1, max: Math.max(1, count), now: (index ?? count - 1) + 1, text: valueText }}
      accessibilityActions={[{ name: "increment" }, { name: "decrement" }]}
      onAccessibilityAction={(event) => step(event.nativeEvent.actionName === "increment" ? "ArrowRight" : "ArrowLeft")}
      style={{ bottom: 0, left: 0, position: "absolute", right: 0, top: 0 }}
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

/** A line chart on a time axis, drawn from tokens with react-native-svg. The axis text is ordinary text, so it stays
 * sharp at every width. Pressing and holding it reads one point. */
export function LineChart(props: LineChartProps) {
  const { label, series, yFormat, xFormat, height = 220, baseline, legend = false, domain } = props;
  const t = useT();
  const colors = useColors();
  const axis = useMemo(() => scaleOf(series, domain, baseline), [series, domain, baseline]);
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((share) => axis.v0 + (axis.v1 - axis.v0) * share);
  const xTicks = [0, 0.5, 1].map((share) => axis.t0 + (axis.t1 - axis.t0) * share);
  const floor = baseline ?? axis.v0;

  const times = [...new Set(series.flatMap((s) => s.points.map((p) => p.t)))].sort((a, b) => a - b);
  const scrub = useScrub(times.length, (share) => nearestIndex(times, axis.t0 + share * (axis.t1 - axis.t0)), props.defaultPoint);
  const { index, width } = scrub;
  const valueFormat = props.valueFormat ?? yFormat;
  const picked = index === null ? undefined : times[index];
  const onTime = (props.xKind ?? ((times[0] ?? 0) > 1e10 ? "time" : "value")) === "time";
  const headOf = (at: number): string[] => {
    if (!onTime) {
      return [(props.pointFormat ?? xFormat)(at)];
    }
    // The bucket of the point drawn at this time, when the series is thinned.
    const bucket = series.flatMap((s) => s.points).find((p) => p.t === at && p.bars !== undefined);
    return pointerTime(at, bucket?.last, bucket?.bars);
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
  const px = (at: number) => ((at - axis.t0) / (axis.t1 - axis.t0)) * width;
  const py = (v: number) => height - ((v - axis.v0) / (axis.v1 - axis.v0)) * height;
  const x = picked === undefined ? 0 : px(picked);
  const heights = readings.flatMap((reading) => (reading.v === null ? [] : [py(reading.v) / height]));
  // The readout takes the half of the plot the lines are not in.
  const side = heights.reduce((sum, value) => sum + value, 0) < heights.length * 0.5 ? "bottom" : "top";

  // A chart with nothing to draw has no point to read (Spec 16 section 17.4, states).
  if (times.length === 0) {
    return (
      <View style={{ alignItems: "center", height, justifyContent: "center" }} accessibilityRole="image" accessibilityLabel={label}>
        <NativeText style={{ color: colors.text.muted, fontSize: scale.md }}>No values to draw</NativeText>
      </View>
    );
  }

  return (
    <View style={{ gap: space[1], minWidth: 0 }}>
      <View style={{ flexDirection: "row", gap: space[2] }}>
        <View accessible={false} importantForAccessibility="no-hide-descendants" style={{ height, width: 44 }}>
          {yTicks.map((v) => (
            <NativeText key={v} numberOfLines={1} style={{ color: colors.text.muted, fontSize: scale.xs, position: "absolute", right: 0, top: Math.min(height - 14, Math.max(0, py(v) - 7)), ...TABULAR }}>
              {yFormat(v)}
            </NativeText>
          ))}
        </View>
        <View style={{ flex: 1, height }}>
          <View accessibilityRole="image" accessibilityLabel={label} style={{ bottom: 0, left: 0, position: "absolute", right: 0, top: 0 }}>
            {width > 0 ? (
              <Svg width={width} height={height}>
                {yTicks.map((v) => (
                  <Line key={v} x1={0} x2={width} y1={py(v)} y2={py(v)} stroke={colors.chart.grid} strokeWidth={1} />
                ))}
                {props.marks?.map((m) => {
                  const at = px(m);
                  return at < 0 || at > width ? null : <Line key={`mark-${m}`} x1={at} x2={at} y1={0} y2={height} stroke={colors.border.strong} strokeWidth={1} strokeDasharray="2 3" />;
                })}
                {baseline !== undefined ? <Line x1={0} x2={width} y1={py(baseline)} y2={py(baseline)} stroke={colors.border.strong} strokeWidth={1} strokeDasharray="4 3" /> : null}
                {series.map((s) =>
                  s.fill ? <Path key={`${s.id}-fill`} d={path(s.points, axis, width, height, true, floor)} fill={seriesColor(colors, s.color)} fillOpacity={0.15} /> : null,
                )}
                {series.map((s) => (
                  <Path
                    key={s.id}
                    d={path(s.points, axis, width, height, false, floor)}
                    fill="none"
                    stroke={seriesColor(colors, s.color)}
                    strokeWidth={1.75}
                    strokeLinejoin="round"
                    strokeLinecap="round"
                    strokeDasharray={s.dash === undefined ? (s.dashed ? "6 4" : undefined) : DASH_ARRAY[s.dash]}
                  />
                ))}
                {picked === undefined ? null : <Line x1={x} x2={x} y1={0} y2={height} stroke={colors.border.strong} strokeWidth={1} />}
                {readings.map((reading) =>
                  reading.v === null ? null : <Circle key={reading.series.id} cx={x} cy={py(reading.v)} r={4} fill={seriesColor(colors, reading.series.color)} />,
                )}
              </Svg>
            ) : null}
          </View>
          <ScrubControl
            index={index}
            handlers={scrub.handlers}
            step={scrub.step}
            count={times.length}
            name={`Values of ${props.name ?? "the chart"}`}
            valueText={picked === undefined ? NOTHING_PICKED : head.join(", ")}
          />
          {picked === undefined ? null : (
            <View
              pointerEvents="none"
              accessibilityLiveRegion="polite"
              style={{
                backgroundColor: colors.bg.raised,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                borderWidth: borderWidth.thin,
                bottom: side === "bottom" ? space[1] : undefined,
                gap: 2,
                left: Math.max(0, Math.min(Math.max(0, width - 180), x - 90)),
                maxWidth: 180,
                padding: space[2],
                position: "absolute",
                top: side === "top" ? space[1] : undefined,
                ...shadow.popover,
              }}
            >
              {head.map((line) => (
                <NativeText key={line} style={{ color: colors.text.muted, fontSize: scale.xs }}>
                  {line}
                </NativeText>
              ))}
              {readings.map((reading) => (
                <View key={reading.series.id} style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[1] }}>
                  <View style={{ backgroundColor: seriesColor(colors, reading.series.color), height: 3, width: 10 }} />
                  <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{reading.series.label}</NativeText>
                  <NativeText style={{ color: colors.text.default, fontSize: scale.xs, fontWeight: weights.bold, ...TABULAR }}>{reading.text}</NativeText>
                  {reading.reason ? <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{t(reading.reason)}</NativeText> : null}
                </View>
              ))}
            </View>
          )}
        </View>
      </View>
      <View accessible={false} importantForAccessibility="no-hide-descendants" style={{ flexDirection: "row", justifyContent: "space-between", marginLeft: 44 + space[2] }}>
        {xTicks.map((at) => (
          <NativeText key={at} style={{ color: colors.text.muted, fontSize: scale.xs, ...TABULAR }}>
            {xFormat(at)}
          </NativeText>
        ))}
      </View>
      {legend ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[3] }}>
          {series.map((s) => (
            <View key={s.id} style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
              <View accessible={false} style={{ backgroundColor: seriesColor(colors, s.color), height: 3, width: 14 }} />
              <NativeText style={{ color: colors.text.default, fontSize: scale.sm }}>{s.label}</NativeText>
            </View>
          ))}
        </View>
      ) : null}
    </View>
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

const SPARK_HEIGHT = 40;

/** A small trend line with no axes, for a card; the value under it carries the meaning. */
export function Sparkline({ label, values, format, pointLabels, times, tone = "accent", defaultPoint, rest }: SparklineProps) {
  const colors = useColors();
  const count = values.length;
  const scrub = useScrub(count, (share) => indexAtShare(share, count), defaultPoint);
  const { index, width } = scrub;
  const low = Math.min(...values);
  const high = Math.max(...values);
  const span = high - low || 1;
  const x = (at: number) => (at / Math.max(1, count - 1)) * width;
  const y = (v: number) => SPARK_HEIGHT - ((v - low) / span) * SPARK_HEIGHT * 0.9 - SPARK_HEIGHT * 0.05;
  const d = values.map((v, at) => `${at === 0 ? "M" : "L"}${x(at).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");
  const picked = index === null ? undefined : values[index];
  const at = index === null ? undefined : times?.[index];
  const pointLabel = index === null ? "" : at === undefined ? (pointLabels?.[index] ?? `Point ${index + 1} of ${count}`) : pointerTime(at).join(" / ");
  const latest = values[count - 1];
  const stroke = seriesColor(colors, tone);
  return (
    <View style={{ gap: space[1], minWidth: 0 }}>
      <View style={{ height: SPARK_HEIGHT }}>
        <View accessibilityRole="image" accessibilityLabel={label} style={{ bottom: 0, left: 0, position: "absolute", right: 0, top: 0 }}>
          {width > 0 ? (
            <Svg width={width} height={SPARK_HEIGHT}>
              <Path d={d} fill="none" stroke={stroke} strokeWidth={1.75} strokeLinejoin="round" strokeLinecap="round" />
              {picked === undefined || index === null ? null : (
                <>
                  <Line x1={x(index)} x2={x(index)} y1={0} y2={SPARK_HEIGHT} stroke={colors.border.strong} strokeWidth={1} />
                  <Circle cx={x(index)} cy={y(picked)} r={4} fill={stroke} />
                </>
              )}
            </Svg>
          ) : null}
        </View>
        {count > 0 ? (
          <ScrubControl index={index} handlers={scrub.handlers} step={scrub.step} count={count} name={`Values. ${label}`} valueText={picked === undefined ? NOTHING_PICKED : pointLabel} />
        ) : null}
      </View>
      <NativeText accessibilityLiveRegion="polite" style={{ color: colors.text.muted, fontSize: scale.sm, ...TABULAR }}>
        {picked === undefined
          ? (rest ?? (latest === undefined ? "No values yet" : `Latest ${format(latest)}`))
          : at === undefined
            ? `${pointLabel}: ${format(picked)}`
            : `${pointLabel} ${format(picked)}`}
      </NativeText>
    </View>
  );
}
