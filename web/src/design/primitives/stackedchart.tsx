import { useCallback, useRef } from "react";
import { useT } from "../../i18n";
import { ScrubControl, colorVar, type SeriesColor } from "./data";
import { HintButton } from "./hint";
import { pointerTime } from "./pointer";
import { nearestIndex, useScrub } from "./scrub";
import css from "./stackedchart.module.css";

// Several panels on one time axis: the same x scale and the same plot width, one crosshair through all of them,
// one card that says every panel's value at the picked time, and the time axis drawn once at the bottom. Drawn
// from the same SVG building blocks as the line chart (a stretched plot, text and markers as ordinary elements),
// so nothing here reads the window outside a pointer handler.

export type StackedKind = "line" | "area" | "bars";

/** One point of the shared axis: the time, and for a thinned series what the point stands for. */
export interface StackedPoint {
  /** Milliseconds since the epoch. */
  t: number;
  /** The time of the last bar this point stands for (`t` is the first). */
  last?: number | undefined;
  bars?: number | undefined;
}

export interface StackedPanel {
  id: string;
  /** The caption over the panel and the name of its value in the card: "Cumulative return". */
  title: string;
  /** line: a line. area: a line with the fill from zero down, the value axis ends at zero (a drawdown). bars: one bar
   * a point from the zero line, up and down in two colours. */
  kind: StackedKind;
  /** The line of a `line` or `area` panel. */
  color?: SeriesColor | undefined;
  /** One value for each point of the chart; null breaks the line and draws no bar. */
  values: readonly (number | null)[];
  /** A value with its sign and unit, for the card and the readout. */
  format: (value: number) => string;
  /** An axis value; `step` is the distance between two labels, so a format can show a decimal when it must. */
  axisFormat: (value: number, step: number) => string;
  /** What a screen reader hears for the drawing: the start, the end and the extremes. */
  summary: string;
  /** "tall" is the main panel (220 px at most), "short" the others (110 px at most); both shrink with the width. */
  size?: "tall" | "short" | undefined;
  /** A mark beside the caption that explains itself (an example series): its words and what it says on hover or focus. */
  chip?: { label: string; hint: string } | undefined;
}

export interface StackedChartProps {
  /** What the whole chart is: it names the group, and the slider reads "Values of {name}". */
  name: string;
  points: readonly StackedPoint[];
  panels: readonly StackedPanel[];
  /** A tick of the time axis. */
  xFormat: (t: number) => string;
  /** The point shown before anyone points at the chart, as a share along the time axis: 0 first, 1 last. */
  defaultPoint?: number | undefined;
  /** Put the keyboard focus on the chart when it is drawn (the gallery shows the keyboard this way). */
  focused?: boolean | undefined;
}

const TICKS_X = 5;
/** PageUp and PageDown move this many points. */
export const PAGE_POINTS = 10;

export interface Domain {
  lo: number;
  hi: number;
}

/** The value axis of a panel: always holds zero; an area ends at zero; the rest gets a little air. */
export function domainOf(panel: Pick<StackedPanel, "kind" | "values">): Domain {
  let lo = 0;
  let hi = 0;
  for (const value of panel.values) {
    if (value !== null) {
      lo = Math.min(lo, value);
      hi = Math.max(hi, value);
    }
  }
  if (panel.kind === "area") {
    hi = 0;
    if (lo === 0) {
      lo = -0.01;
    }
    return { lo: lo - (hi - lo) * 0.08, hi };
  }
  if (lo === hi) {
    lo = -0.01;
    hi = 0.01;
  }
  const pad = (hi - lo) * 0.08;
  return { lo: lo - pad, hi: hi + pad };
}

function niceStep(raw: number): number {
  const power = 10 ** Math.floor(Math.log10(raw));
  const share = raw / power;
  return power * (share <= 1 ? 1 : share <= 2 ? 2 : share <= 5 ? 5 : 10);
}

/** Round values inside the domain, a whole multiple of a round step apart. */
export function niceTicks(domain: Domain, count: number): { step: number; values: number[] } {
  const step = niceStep((domain.hi - domain.lo) / Math.max(1, count - 1));
  const first = Math.ceil(domain.lo / step - 1e-9);
  const last = Math.floor(domain.hi / step + 1e-9);
  const values: number[] = [];
  for (let k = first; k <= last; k += 1) {
    values.push(Number((k * step).toPrecision(12)));
  }
  return { step, values };
}

interface Scale {
  t0: number;
  t1: number;
}

const percentAt = (t: number, scale: Scale) => ((t - scale.t0) / (scale.t1 - scale.t0)) * 100;
const heightAt = (value: number, domain: Domain) => 100 - ((value - domain.lo) / (domain.hi - domain.lo)) * 100;

function linePath(times: readonly number[], values: readonly (number | null)[], scale: Scale, domain: Domain, close: boolean): string {
  const segments: { x: number; y: number }[][] = [[]];
  values.forEach((value, index) => {
    if (value === null) {
      segments.push([]);
    } else {
      segments[segments.length - 1]?.push({ x: percentAt(times[index] ?? 0, scale), y: heightAt(value, domain) });
    }
  });
  const floor = heightAt(0, domain);
  return segments
    .filter((segment) => segment.length > 0)
    .map((segment) => {
      const line = segment.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(2)} ${p.y.toFixed(2)}`).join(" ");
      const first = segment[0];
      const last = segment[segment.length - 1];
      return close && first && last ? `${line} L${last.x.toFixed(2)} ${floor.toFixed(2)} L${first.x.toFixed(2)} ${floor.toFixed(2)} Z` : line;
    })
    .join(" ");
}

/** One path for the bars on one side of zero: a thin rectangle for each point. */
function barsPath(times: readonly number[], values: readonly (number | null)[], scale: Scale, domain: Domain, up: boolean): string {
  const width = (100 / Math.max(1, times.length)) * 0.7;
  const zero = heightAt(0, domain);
  const parts: string[] = [];
  values.forEach((value, index) => {
    if (value === null || value === 0 || value > 0 !== up) {
      return;
    }
    const x = percentAt(times[index] ?? 0, scale) - width / 2;
    parts.push(`M${x.toFixed(2)} ${zero.toFixed(2)} h${width.toFixed(2)} V${heightAt(value, domain).toFixed(2)} h${(-width).toFixed(2)} Z`);
  });
  return parts.join(" ");
}

/** The colour a value of a bars panel is drawn in: the sign says it as well, in the card. */
function signColor(value: number): SeriesColor {
  return value < 0 ? "bad" : "good";
}

export function StackedChart(props: StackedChartProps) {
  const { name, points, panels, xFormat } = props;
  const t = useT();
  const times = points.map((point) => point.t);
  const count = times.length;
  const scale: Scale = { t0: times[0] ?? 0, t1: Math.max(times[count - 1] ?? 0, (times[0] ?? 0) + 1) };
  const { area, index, handlers, control } = useScrub(count, (share) => nearestIndex(times, scale.t0 + share * (scale.t1 - scale.t0)), props.defaultPoint, {
    page: PAGE_POINTS,
    tap: true,
  });
  // The keyboard focus goes to the chart once, when it is first drawn.
  const focusedOnce = useRef(false);
  const slider = useCallback(
    (element: HTMLElement | null) => {
      control(element);
      if (element && props.focused === true && !focusedOnce.current) {
        focusedOnce.current = true;
        element.focus({ preventScroll: true });
      }
    },
    [control, props.focused],
  );

  // The pointer leaving puts the crosshair away, unless the keyboard is what put it there.
  const pointerHandlers = {
    ...handlers,
    onPointerLeave: (event: Parameters<typeof handlers.onPointerLeave>[0]) => {
      if (!event.currentTarget.matches(":focus-visible")) {
        handlers.onPointerLeave(event);
      }
    },
  };

  if (count === 0) {
    return (
      <figure className={css.chart}>
        <div className={css.nothing}>No values to draw</div>
      </figure>
    );
  }

  const picked = index === null ? undefined : points[index];
  const head = picked === undefined ? [] : pointerTime(picked.t, picked.last, picked.bars);
  const readings = panels.map((panel) => {
    const value = index === null ? null : (panel.values[index] ?? null);
    return { panel, value, text: value === null ? "-" : panel.format(value) };
  });
  const x = picked === undefined ? 0 : percentAt(picked.t, scale);
  const spoken = picked === undefined ? "No point picked. Use the arrow keys." : `${head.join(", ")}. ${readings.map((r) => `${t(r.panel.title)} ${r.text}`).join("; ")}`;
  const xTicks = Array.from({ length: TICKS_X }, (_, k) => scale.t0 + ((scale.t1 - scale.t0) * k) / (TICKS_X - 1));

  return (
    <figure className={css.chart} aria-label={t(name)}>
      <div ref={area} className={css.rows}>
        {panels.map((panel) => {
          const domain = domainOf(panel);
          const size = panel.size ?? "short";
          const ticks = niceTicks(domain, size === "tall" ? 5 : 3);
          const zero = heightAt(0, domain);
          const reading = readings.find((r) => r.panel.id === panel.id);
          return (
            <div key={panel.id} className={css.panel}>
              <div className={css.head}>
                <span className={css.title}>{panel.title}</span>
                {panel.chip ? (
                  <HintButton lines={[t(panel.chip.hint)]} className={css.chipButton}>
                    <span className={css.chip}>{panel.chip.label}</span>
                  </HintButton>
                ) : null}
              </div>
              <div className={css.yAxis} data-size={size} aria-hidden="true">
                {ticks.values.map((value) => (
                  <span key={value} className={css.yTick} style={{ top: `${heightAt(value, domain)}%` }}>
                    {panel.axisFormat(value, ticks.step)}
                  </span>
                ))}
              </div>
              <div className={css.plot} data-size={size}>
                <div className={css.picture} role="img" aria-label={panel.summary}>
                  <svg className={css.svg} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
                    {ticks.values.map((value) => (
                      <line key={value} x1="0" x2="100" y1={heightAt(value, domain)} y2={heightAt(value, domain)} className={css.grid} />
                    ))}
                    <line x1="0" x2="100" y1={zero} y2={zero} className={css.zero} />
                    {panel.kind === "bars" ? (
                      <>
                        <path d={barsPath(times, panel.values, scale, domain, true)} className={css.bar} style={{ fill: colorVar.good, stroke: colorVar.good }} />
                        <path d={barsPath(times, panel.values, scale, domain, false)} className={css.bar} style={{ fill: colorVar.bad, stroke: colorVar.bad }} />
                      </>
                    ) : (
                      <>
                        {panel.kind === "area" ? (
                          <path d={linePath(times, panel.values, scale, domain, true)} className={css.fill} style={{ fill: colorVar[panel.color ?? "bad"] }} />
                        ) : null}
                        <path d={linePath(times, panel.values, scale, domain, false)} className={css.line} style={{ stroke: colorVar[panel.color ?? "s1"] }} />
                      </>
                    )}
                  </svg>
                </div>
                {picked !== undefined && reading && reading.value !== null ? (
                  <span
                    className={css.marker}
                    data-panel={panel.id}
                    style={{
                      insetInlineStart: `${x}%`,
                      top: `${heightAt(reading.value, domain)}%`,
                      background: colorVar[panel.kind === "bars" ? signColor(reading.value) : (panel.color ?? "s1")],
                    }}
                    aria-hidden="true"
                  />
                ) : null}
              </div>
            </div>
          );
        })}
        <div className={css.overlay}>
          <ScrubControl index={index} handlers={pointerHandlers} control={slider} count={count} name={`Values of ${name}`} valueText={spoken} />
          {picked === undefined ? null : (
            <>
              <span className={css.crosshair} style={{ insetInlineStart: `${x}%` }} aria-hidden="true" />
              <div className={css.card} data-side={x < 50 ? "after" : "before"} style={{ insetInlineStart: `${x}%` }} aria-hidden="true" data-testid="stacked-card">
                {head.map((line, k) => (
                  <span key={line} className={css.cardTime} data-extra={k === 1 || undefined}>
                    {line}
                  </span>
                ))}
                {readings.map((reading) => (
                  <span key={reading.panel.id} className={css.cardRow}>
                    <span
                      className={css.key}
                      data-kind={reading.panel.kind}
                      style={{ background: colorVar[reading.panel.kind === "bars" ? (reading.value === null ? "muted" : signColor(reading.value)) : (reading.panel.color ?? "s1")] }}
                    />
                    <span className={css.cardName}>{reading.panel.title}</span>
                    <span className={css.cardValue}>{reading.text}</span>
                  </span>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
      <div className={css.xAxis} aria-hidden="true">
        {xTicks.map((tick, k) => {
          const at = percentAt(tick, scale);
          return (
            <span key={tick} className={css.xTick} data-odd={k % 2 === 1 || undefined} style={{ insetInlineStart: `${at}%`, transform: `translateX(-${at}%)` }}>
              {xFormat(tick)}
            </span>
          );
        })}
      </div>
      <div className={css.readout} role="group" aria-label="Picked point">
        <span className={css.readoutLabel}>Picked point</span>
        {picked === undefined ? (
          <span className={css.readoutNone}>None. Point at the chart, tap it, or use the arrow keys, Home, End, Page up and Page down.</span>
        ) : (
          <>
            <span className={css.readoutTime}>{head[0]}</span>
            {readings.map((reading) => (
              <span key={reading.panel.id} className={css.readoutItem}>
                {`${t(reading.panel.title)} `}
                <span className={css.readoutValue}>{reading.text}</span>
              </span>
            ))}
          </>
        )}
      </div>
    </figure>
  );
}
