import { useMemo } from "react";
import { useT } from "../i18n";
import { NOTHING_PICKED, ScrubControl } from "../../../design/primitives/data";
import { pointerTime } from "../../../design/primitives/pointer";
import { nearestIndex, useScrub } from "../../../design/primitives/scrub";
import css from "../../../design/primitives/viewplot.module.css";
import { axisTime, HEIGHTS, Legend, SeriesMark, Stat, seriesLook, useHidden, type ChartHeight } from "./viewchartkit";
import { decimate, formatAxis, formatValue, NO_VALUE, summarize, type ViewFormatSpec, type ViewToneName } from "../../../design/primitives/viewformat";

// LineChart and AreaChart of a plugin's view (PLG-49): up to 16 series on one axis, a time axis from the ISO `times` (or the place of
// the value), a gap where a value is null, at most about 600 points drawn however many were sent (the lowest and the highest of
// every bucket stay), a key that hides a series, and a read-out by pointer and by keyboard (arrows, Home, End, Page keys, Escape).

export interface ViewLinesSeries {
  name: string;
  values: readonly (number | null)[];
  tone?: ViewToneName | undefined;
}

export interface ViewLinesProps {
  /** The chart's name: its title, or what it is when it has none. Read out; drawn only when `title` is given. */
  label: string;
  title?: string | undefined;
  /** Each point's time, in ms since the epoch, rising. Without it the axis is the place of the value. */
  times?: readonly number[] | undefined;
  series: readonly ViewLinesSeries[];
  format?: ViewFormatSpec | undefined;
  yMin?: number | undefined;
  yMax?: number | undefined;
  height?: ChartHeight | undefined;
  /** Fill under the line (AreaChart). */
  area?: boolean | undefined;
  /** Series piled on one another (AreaChart); a null counts as 0. */
  stacked?: boolean | undefined;
  /** The place read before anyone points (the gallery): a share along the axis, 0 first, 1 last. */
  defaultPoint?: number | undefined;
}

const BUCKETS = 300;
const TICKS = [0, 0.25, 0.5, 0.75, 1];

function segments(points: readonly { x: number; y: number | null }[]): string {
  let out = "";
  let open = false;
  for (const point of points) {
    if (point.y === null) {
      open = false;
      continue;
    }
    out += `${open ? "L" : "M"}${point.x.toFixed(2)} ${point.y.toFixed(2)} `;
    open = true;
  }
  return out.trim();
}

interface PathInput {
  shown: readonly number[];
  drawn: ReadonlyMap<number, (number | null)[]>;
  xs: readonly number[];
  v0: number;
  v1: number;
  area: boolean;
  stacked: boolean;
}

/** The line and the fill of each series that is shown, in the plot's 0 to 100 box. */
function pathsOf({ shown, drawn, xs, v0, v1, area, stacked }: PathInput): { i: number; line: string; fill: string }[] {
  const count = xs.length;
  const x0 = xs[0] ?? 0;
  const x1 = xs[count - 1] ?? 1;
  const x = (i: number) => (count < 2 ? 50 : (((xs[i] ?? 0) - x0) / (x1 - x0 || 1)) * 100);
  const y = (v: number) => 100 - ((v - v0) / (v1 - v0 || 1)) * 100;
  return shown.map((i, place) => {
    const kept = decimate(drawn.get(i) ?? [], BUCKETS);
    const top = kept.map((p) => ({ x: x(p.index), y: p.value === null ? null : y(p.value) }));
    let fill = "";
    if (area && stacked) {
      const below = drawn.get(shown[place - 1] ?? -1);
      const back = [...kept].reverse().map((p) => `L${x(p.index).toFixed(2)} ${y(below?.[p.index] ?? 0).toFixed(2)}`);
      fill = `${segments(top)} ${back.join(" ")} Z`;
    } else if (area) {
      fill = fillOf(top, y(Math.max(v0, Math.min(0, v1))));
    }
    return { i, line: segments(top), fill };
  });
}

export function ViewLines(props: ViewLinesProps) {
  const { label, series, format, area = false, stacked = false } = props;
  const t = useT();
  const [hidden, toggle] = useHidden();
  const px = HEIGHTS[props.height ?? "md"];
  const count = Math.max(props.times?.length ?? 0, ...series.map((s) => s.values.length));
  const xs = useMemo(() => Array.from({ length: count }, (_, i) => props.times?.[i] ?? i), [count, props.times]);
  const looks = series.map((s, i) => seriesLook(i, s.tone));
  const shown = useMemo(() => series.map((_, i) => i).filter((i) => !hidden.has(i)), [series, hidden]);

  // The values as drawn: piled when stacked, as sent otherwise.
  const drawn = useMemo(() => {
    const out = new Map<number, (number | null)[]>();
    let running: number[] = new Array<number>(count).fill(0);
    for (const i of shown) {
      const values = series[i]?.values ?? [];
      if (stacked) {
        running = running.map((total, at) => total + (values[at] ?? 0));
        out.set(i, [...running]);
      } else {
        out.set(i, Array.from({ length: count }, (_, at) => values[at] ?? null));
      }
    }
    return out;
  }, [series, shown, stacked, count]);

  const all = [...drawn.values()].flat();
  const finite = all.filter((v): v is number => v !== null && Number.isFinite(v));
  let low = finite.length ? Math.min(...finite) : 0;
  let high = finite.length ? Math.max(...finite) : 1;
  if (area || stacked) {
    low = Math.min(low, 0);
  }
  if (low === high) {
    const pad = low === 0 ? 1 : Math.abs(low) * 0.05;
    low -= pad;
    high += pad;
  }
  const padding = area || stacked ? 0 : (high - low) * 0.06;
  const v0 = props.yMin ?? low - (area ? 0 : padding);
  const v1 = props.yMax ?? high + padding;
  const y = (v: number) => 100 - ((v - v0) / (v1 - v0 || 1)) * 100;
  const x0 = xs[0] ?? 0;
  const x1 = xs[count - 1] ?? 1;
  const x = (i: number) => (count < 2 ? 50 : (((xs[i] ?? 0) - x0) / (x1 - x0 || 1)) * 100);
  const timed = props.times !== undefined && props.times.length > 0;

  const { area: scrubArea, index, handlers, control } = useScrub(count, (share) => nearestIndex(xs, x0 + share * (x1 - x0)), props.defaultPoint);

  const paths = useMemo(
    () => pathsOf({ shown, drawn, xs, v0, v1, area, stacked }),
    [shown, drawn, xs, v0, v1, area, stacked],
  );

  if (count === 0 || series.length === 0) {
    return (
      <div className={css.nothing} style={{ height: px }} role="img" aria-label={label}>
        {t("No values to draw")}
      </div>
    );
  }

  const own = shown.flatMap((i) => series[i]?.values ?? []);
  const sum = summarize(shown.length === 1 ? (series[shown[0] ?? 0]?.values ?? []) : own);
  const named = (n: number | null) => (n === null ? NO_VALUE : formatValue(n, format));
  const spanMs = x1 - x0;
  const xLabel = (at: number) => (timed ? axisTime(xs[at] ?? 0, spanMs) : String((at ?? 0) + 1));
  const ticks = count < 2 ? [0] : [0, Math.floor((count - 1) / 2), count - 1];

  const picked = index === null ? undefined : index;
  const head = picked === undefined ? [] : timed ? pointerTime(xs[picked] ?? 0) : [t("Point {} of {}", String(picked + 1), String(count))];
  const readings =
    picked === undefined
      ? []
      : shown.map((i) => ({ i, name: series[i]?.name ?? "", look: looks[i], text: named(series[i]?.values[picked] ?? null), at: drawn.get(i)?.[picked] ?? null }));
  const px100 = picked === undefined ? 0 : x(picked);
  const heights = readings.flatMap((r) => (r.at === null ? [] : [y(r.at)]));
  const side = heights.reduce((total, h) => total + h, 0) < heights.length * 50 ? "bottom" : "top";
  const words = (list: typeof readings) => list.map((r) => `${r.name} ${r.text}`).join("; ");
  const overall =
    shown.length <= 3
      ? shown.map((i) => {
          const s = summarize(series[i]?.values ?? []);
          return `${series[i]?.name ?? ""}: ${t("last {}, min {}, max {}", named(s.last), named(s.min), named(s.max))}`;
        })
      : [t("{} series: min {}, max {}", String(shown.length), named(sum.min), named(sum.max))];
  const summaryText = `${label}. ${t("{} points", String(count))}. ${overall.join(". ")}`;

  return (
    <figure className={css.chart}>
      <div className={css.head}>
        {props.title ? (
          <p className={css.title} translate="no">
            {props.title}
          </p>
        ) : (
          <span />
        )}
        <p className={css.summary} aria-hidden="true">
          {shown.length === 1 ? <Stat label={t("Latest")}>{named(sum.last)}</Stat> : <Stat label={t("Series")}>{shown.length === series.length ? String(series.length) : t("{} of {}", String(shown.length), String(series.length))}</Stat>}
          <Stat label={t("Min")}>{named(sum.min)}</Stat>
          <Stat label={t("Max")}>{named(sum.max)}</Stat>
        </p>
      </div>
      <div className={css.plotRow}>
        <div className={css.yAxis} style={{ height: px }} aria-hidden="true">
          {TICKS.map((share) => {
            const value = v0 + (v1 - v0) * share;
            return (
              <span key={share} className={css.yTick} style={{ top: `${y(value)}%` }}>
                {formatAxis(value, format, v1 - v0)}
              </span>
            );
          })}
        </div>
        <div ref={scrubArea} className={css.plot} style={{ height: px }}>
          <div className={css.picture} role="img" aria-label={summaryText}>
            <svg className={css.svg} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              {TICKS.map((share) => (
                <line key={share} x1="0" x2="100" y1={y(v0 + (v1 - v0) * share)} y2={y(v0 + (v1 - v0) * share)} className={css.grid} />
              ))}
              {v0 < 0 && v1 > 0 ? <line x1="0" x2="100" y1={y(0)} y2={y(0)} className={css.zero} /> : null}
              {area ? paths.map((p) => <path key={`f${p.i}`} d={p.fill} className={css.fill} style={{ fill: looks[p.i]?.color }} />) : null}
              {paths.map((p) => (
                <path key={p.i} d={p.line} className={css.line} style={{ stroke: looks[p.i]?.color, strokeDasharray: looks[p.i]?.dash }} />
              ))}
            </svg>
          </div>
          <ScrubControl index={index} handlers={handlers} control={control} name={`${t("Values of")} ${label}`} count={count} valueText={picked === undefined ? t(NOTHING_PICKED) : head.join(", ")} />
          {picked === undefined ? null : (
            <>
              <span className={css.crosshair} style={{ insetInlineStart: `${px100}%` }} aria-hidden="true" />
              {readings.map((r) =>
                r.at === null ? null : <span key={r.i} className={css.marker} style={{ insetInlineStart: `${px100}%`, top: `${y(r.at)}%`, background: r.look?.color }} aria-hidden="true" />,
              )}
              <div className={css.readout} data-side={side} style={{ insetInlineStart: `${px100}%`, transform: `translateX(-${px100}%)` }} aria-hidden="true">
                {head.map((line) => (
                  <span key={line} className={css.readoutHead}>
                    {line}
                  </span>
                ))}
                {readings.slice(0, 18).map((r) => (
                  <span key={r.i} className={css.readoutRow}>
                    {r.look ? <SeriesMark look={r.look} line={false} /> : null}
                    <span className={css.readoutName} translate="no">
                      {r.name}
                    </span>
                    <span className={css.readoutValue}>{r.text}</span>
                  </span>
                ))}
              </div>
            </>
          )}
          <span className={css.hidden} aria-live="polite">
            {picked === undefined ? "" : `${head.join(", ")}. ${words(readings)}`}
          </span>
        </div>
      </div>
      <div className={css.xAxis} aria-hidden="true">
        {ticks.map((at) => (
          <span key={at} className={css.xTick}>
            {xLabel(at)}
          </span>
        ))}
      </div>
      {shown.length === 0 ? <p className={css.summary}>{t("All series are hidden. Press a name below to show it.")}</p> : null}
      {series.length > 1 || series.some((s) => s.name) ? <Legend items={series.map((s, i) => ({ name: s.name, look: looks[i] ?? seriesLook(i) }))} hidden={hidden} onToggle={toggle} /> : null}
    </figure>
  );
}

/** The closed shape under a line, one for each stretch between gaps. */
function fillOf(points: readonly { x: number; y: number | null }[], floor: number): string {
  let out = "";
  let run: { x: number; y: number }[] = [];
  const close = () => {
    const first = run[0];
    const last = run[run.length - 1];
    if (first && last) {
      out += `M${first.x.toFixed(2)} ${first.y.toFixed(2)} ${run
        .slice(1)
        .map((p) => `L${p.x.toFixed(2)} ${p.y.toFixed(2)}`)
        .join(" ")} L${last.x.toFixed(2)} ${floor.toFixed(2)} L${first.x.toFixed(2)} ${floor.toFixed(2)} Z `;
    }
    run = [];
  };
  for (const point of points) {
    if (point.y === null) {
      close();
    } else {
      run.push({ x: point.x, y: point.y });
    }
  }
  close();
  return out.trim();
}
