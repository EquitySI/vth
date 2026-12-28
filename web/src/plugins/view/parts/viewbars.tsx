import { useT } from "../i18n";
import { NOTHING_PICKED, ScrubControl } from "../../../design/primitives/data";
import { useScrub } from "../../../design/primitives/scrub";
import css from "../../../design/primitives/viewplot.module.css";
import { HEIGHTS, Legend, SeriesMark, Stat, seriesLook, useHidden, type ChartHeight } from "./viewchartkit";
import { formatAxis, formatValue, NO_VALUE, summarize, type ViewFormatSpec, type ViewToneName } from "../../../design/primitives/viewformat";

// BarChart of a plugin's view (PLG-49): one group of bars for each category, one bar for each series (side by side, or piled when
// `stacked`), upright or `horizontal`. Bars are boxes, so a hatch can mark the series that share a colour: a series is told apart by
// its place in the group, its legend mark, its hatch and the read-out, never by colour alone.

export interface ViewBarsSeries {
  name: string;
  values: readonly number[];
  tone?: ViewToneName | undefined;
}

export interface ViewBarsProps {
  label: string;
  title?: string | undefined;
  categories: readonly string[];
  series: readonly ViewBarsSeries[];
  stacked?: boolean | undefined;
  horizontal?: boolean | undefined;
  format?: ViewFormatSpec | undefined;
  height?: ChartHeight | undefined;
  /** The category read before anyone points (the gallery): a share along the axis. */
  defaultPoint?: number | undefined;
}

const TICKS = [0, 0.25, 0.5, 0.75, 1];

export function ViewBars(props: ViewBarsProps) {
  const { label, categories, series, format, stacked = false, horizontal = false } = props;
  const t = useT();
  const [hidden, toggle] = useHidden();
  const count = categories.length;
  const looks = series.map((s, i) => seriesLook(i, s.tone));
  const shown = series.map((_, i) => i).filter((i) => !hidden.has(i));
  const px = horizontal ? Math.min(640, Math.max(HEIGHTS[props.height ?? "md"], count * 16)) : HEIGHTS[props.height ?? "md"];
  const { area, index, handlers, control } = useScrub(count, (share) => Math.min(count - 1, Math.max(0, Math.floor(share * count))), props.defaultPoint);

  // Where every bar starts and ends along the value axis, for each category.
  const spans = categories.map((_, at) => {
    let up = 0;
    let down = 0;
    return shown.map((i) => {
      const value = series[i]?.values[at] ?? 0;
      if (!stacked) {
        return { i, from: 0, to: value };
      }
      if (value >= 0) {
        const from = up;
        up += value;
        return { i, from, to: up };
      }
      const from = down;
      down += value;
      return { i, from, to: down };
    });
  });
  const ends = spans.flat().flatMap((s) => [s.from, s.to]);
  const v0 = Math.min(0, ...ends);
  const v1 = Math.max(0, ...ends, v0 + 1e-9);
  const along = (v: number) => ((v - v0) / (v1 - v0 || 1)) * 100;

  if (count === 0 || series.length === 0) {
    return (
      <div className={css.nothing} style={{ height: px }} role="img" aria-label={label}>
        {t("No values to draw")}
      </div>
    );
  }

  const all = shown.flatMap((i) => series[i]?.values ?? []);
  const sum = summarize(all);
  const named = (n: number | null) => (n === null ? NO_VALUE : formatValue(n, format));
  const every = Math.max(1, Math.ceil(count / (horizontal ? Math.max(4, Math.floor(px / 18)) : 10)));
  const picked = index === null ? undefined : index;
  const readings = picked === undefined ? [] : shown.map((i) => ({ i, name: series[i]?.name ?? "", look: looks[i], value: series[i]?.values[picked] ?? 0 }));
  const total = readings.reduce((t, r) => t + r.value, 0);
  const words = picked === undefined ? "" : `${categories[picked]}. ${readings.map((r) => `${r.name} ${named(r.value)}`).join("; ")}${stacked && readings.length > 1 ? `; ${t("Total")} ${named(total)}` : ""}`;
  const slot = 100 / count;
  const lines = shown.length === 0 ? [] : series.map((s) => s.name);
  const summaryText = `${label}. ${t(count === 1 ? "1 category" : "{} categories", String(count))}, ${t("{} series", String(shown.length))}. ${t("Min")} ${named(sum.min)}, ${t("Max")} ${named(sum.max)}`;

  // A box on the plot: the category's slot across, the value's span along. Upright, the value is the height.
  const box = (at: number, part: number, parts: number, from: number, to: number) => {
    const lane = slot * 0.7;
    const start = at * slot + slot * 0.15 + (lane / parts) * part;
    const width = lane / parts;
    const lo = along(Math.min(from, to));
    const size = Math.max(0.4, Math.abs(along(to) - along(from)));
    return horizontal
      ? { insetInlineStart: `${lo}%`, width: `${size}%`, top: `${start}%`, height: `${width}%` }
      : { left: `${start}%`, width: `${width}%`, bottom: `${lo}%`, height: `${size}%` };
  };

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
          <Stat label={t(count === 1 ? "1 category" : "{} categories", String(count))}>{""}</Stat>
          <Stat label={t("Min")}>{named(sum.min)}</Stat>
          <Stat label={t("Max")}>{named(sum.max)}</Stat>
        </p>
      </div>
      <div className={css.plotRow}>
        {horizontal ? (
          <div className={css.yAxis} style={{ height: px, width: 96 }} aria-hidden="true">
            {categories.map((name, at) =>
              at % every === 0 ? (
                <span key={`${at}:${name}`} className={css.yTick} data-wide="" style={{ top: `${(at + 0.5) * slot}%` }} translate="no">
                  {name}
                </span>
              ) : null,
            )}
          </div>
        ) : (
          <div className={css.yAxis} style={{ height: px }} aria-hidden="true">
            {TICKS.map((share) => (
              <span key={share} className={css.yTick} style={{ top: `${100 - share * 100}%` }}>
                {formatAxis(v0 + (v1 - v0) * share, format, v1 - v0)}
              </span>
            ))}
          </div>
        )}
        <div ref={area} className={css.plot} style={{ height: px }}>
          <div className={css.picture} role="img" aria-label={summaryText}>
            <svg className={css.svg} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              {TICKS.map((share) =>
                horizontal ? (
                  <line key={share} x1={share * 100} x2={share * 100} y1="0" y2="100" className={css.grid} />
                ) : (
                  <line key={share} x1="0" x2="100" y1={100 - share * 100} y2={100 - share * 100} className={css.grid} />
                ),
              )}
              {v0 < 0 ? (
                horizontal ? (
                  <line x1={along(0)} x2={along(0)} y1="0" y2="100" className={css.zero} />
                ) : (
                  <line x1="0" x2="100" y1={100 - along(0)} y2={100 - along(0)} className={css.zero} />
                )
              ) : null}
            </svg>
            {picked === undefined ? null : (
              <span className={css.band} style={horizontal ? { insetInlineStart: 0, width: "100%", top: `${picked * slot}%`, height: `${slot}%` } : { top: 0, height: "100%", left: `${picked * slot}%`, width: `${slot}%` }} aria-hidden="true" />
            )}
            {spans.map((bars, at) =>
              bars.map((bar, part) => (
                <span
                  key={`${at}:${bar.i}`}
                  className={css.rect}
                  data-pattern={looks[bar.i]?.pattern || undefined}
                  style={{ ...box(at, stacked ? 0 : part, stacked ? 1 : bars.length, bar.from, bar.to), backgroundColor: looks[bar.i]?.color }}
                />
              )),
            )}
          </div>
          <ScrubControl index={index} handlers={handlers} control={control} name={`${t("Values of")} ${label}`} count={count} valueText={picked === undefined ? t(NOTHING_PICKED) : (categories[picked] ?? "")} />
          {picked === undefined ? null : (
            <div className={css.readout} data-side="top" style={horizontal ? { insetInlineEnd: 0, top: `${Math.min(70, picked * slot)}%` } : { insetInlineStart: `${(picked + 0.5) * slot}%`, transform: `translateX(-${((picked + 0.5) * slot).toFixed(1)}%)` }} aria-hidden="true">
              <span className={css.readoutHead} translate="no">
                {categories[picked]}
              </span>
              {readings.slice(0, 18).map((r) => (
                <span key={r.i} className={css.readoutRow}>
                  {r.look ? <SeriesMark look={r.look} line={false} /> : null}
                  <span className={css.readoutName} translate="no">
                    {r.name}
                  </span>
                  <span className={css.readoutValue}>{named(r.value)}</span>
                </span>
              ))}
              {stacked && readings.length > 1 ? (
                <span className={css.readoutRow}>
                  <span className={css.readoutName}>{t("Total")}</span>
                  <span className={css.readoutValue}>{named(total)}</span>
                </span>
              ) : null}
            </div>
          )}
          <span className={css.hidden} aria-live="polite">
            {words}
          </span>
        </div>
      </div>
      {horizontal ? (
        <div className={css.xAxis} style={{ marginInlineStart: 104 }} aria-hidden="true">
          {TICKS.filter((_, at) => at % 2 === 0).map((share) => (
            <span key={share} className={css.xTick}>
              {formatAxis(v0 + (v1 - v0) * share, format, v1 - v0)}
            </span>
          ))}
        </div>
      ) : (
        <div className={css.names} data-dense={every > 1 ? "" : undefined} aria-hidden="true">
          {categories.map((name, at) => (
            <span key={`${at}:${name}`} className={css.name} translate="no">
              {at % every === 0 || at === count - 1 ? name : ""}
            </span>
          ))}
        </div>
      )}
      {lines.length > 0 && (series.length > 1 || series[0]?.name) ? <Legend items={series.map((s, i) => ({ name: s.name, look: looks[i] ?? seriesLook(i) }))} hidden={hidden} onToggle={toggle} /> : null}
      {shown.length === 0 ? <p className={css.summary}>{t("All series are hidden. Press a name below to show it.")}</p> : null}
    </figure>
  );
}
