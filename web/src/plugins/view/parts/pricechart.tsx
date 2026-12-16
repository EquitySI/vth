import { useT } from "../i18n";
import { NOTHING_PICKED, ScrubControl } from "../../../design/primitives/data";
import { Icon } from "../../../design/primitives/icons";
import { pointerTime } from "../../../design/primitives/pointer";
import css from "./pricechart.module.css";
import { useScrub } from "../../../design/primitives/scrub";

// Price bars with their volume under them: one candle for a bar or for a bucket of bars. A candle that closed at
// or above its open is hollow, one that closed below is filled, so the two differ by more than their colour.
// A mouse, a held finger or the arrow keys read one candle (Spec 16 section 17.4).

export interface PriceBar {
  /** The bar's time, or the first time of its bucket, in ms since the epoch. */
  t: number;
  /** The last time of the bucket. */
  last?: number | undefined;
  /** How many bars the bucket holds. */
  bars?: number | undefined;
  /** Null where there is no bar. */
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  volume: number | null;
  /** Why there is no bar, when that is known. */
  reason?: string | undefined;
}

export interface PriceChartProps {
  /** What the chart says in words, for screen readers. */
  label: string;
  /** What is drawn, in a few words ("BTCUSDT bars"): names the control that reads its values. */
  name: string;
  bars: readonly PriceBar[];
  /** A price with its unit, for the label. */
  priceFormat: (value: number) => string;
  /** A volume with its unit, for the label. */
  volumeFormat: (value: number) => string;
  /** A short number for the value axes. */
  axisFormat: (value: number) => string;
  xFormat: (t: number) => string;
  height?: number | undefined;
  volumeHeight?: number | undefined;
  /** Draw the volume pane under the candles; true unless it is false (a plugin's candle chart may have no volume). */
  volume?: boolean | undefined;
  /** The candle read before anyone points, as a share along the axis: 0 first, 1 last. */
  defaultPoint?: number | undefined;
  /** One read-out line above the plot in place of the floating box: the open, high, low, close, volume and the change
   * of the candle pointed at, or of the last one while none is. The control under it says the same words. */
  readoutLine?: boolean | undefined;
  /** The time of a candle in the read-out line; the local and the UTC time when not given. */
  timeFormat?: ((t: number) => string) | undefined;
}

/** "+0.31 %", "-0.12 %": a fraction with its sign. */
const changeText = (value: number): string => `${value > 0 ? "+" : value < 0 ? "-" : ""}${Math.abs(value * 100).toFixed(2)}\u00a0%`;

const FIELDS = [
  ["Open", "open"],
  ["High", "high"],
  ["Low", "low"],
  ["Close", "close"],
  ["Volume", "volume"],
] as const;

export function PriceChart(props: PriceChartProps) {
  const { label, bars, axisFormat, xFormat, height = 260, volumeHeight = 70 } = props;
  const withVolume = props.volume !== false;
  const fields = withVolume ? FIELDS : FIELDS.filter(([, key]) => key !== "volume");
  const t = useT();
  const count = bars.length;
  const at = (share: number) => Math.min(count - 1, Math.max(0, Math.floor(share * count)));
  const { area, index, handlers, control } = useScrub(count, at, props.defaultPoint);

  if (count === 0) {
    return (
      <div className={css.nothing} style={{ height }} role="img" aria-label={label}>
        {t("No bars to draw")}
      </div>
    );
  }

  const lows = bars.flatMap((bar) => (bar.low === null ? [] : [bar.low]));
  const highs = bars.flatMap((bar) => (bar.high === null ? [] : [bar.high]));
  const floor = lows.length > 0 ? Math.min(...lows) : 0;
  const ceiling = highs.length > 0 ? Math.max(...highs) : 1;
  const pad = (ceiling - floor || Math.abs(floor) * 0.01 || 1) * 0.06;
  const v0 = floor - pad;
  const v1 = ceiling + pad;
  const most = Math.max(1, ...bars.map((bar) => bar.volume ?? 0));
  const y = (v: number) => 100 - ((v - v0) / (v1 - v0)) * 100;
  const slot = 100 / count;
  const x = (i: number) => (i + 0.5) * slot;
  const priceTicks = [0, 0.25, 0.5, 0.75, 1].map((share) => v0 + (v1 - v0) * share);
  const xTicks = [0, Math.floor((count - 1) / 2), count - 1].map((i) => bars[i]?.t ?? 0);

  const picked = index === null ? undefined : bars[index];
  const head = picked ? pointerTime(picked.t, picked.last, picked.bars) : [];
  const readings = picked
    ? fields.map(([field, key]) => {
        const value = picked[key];
        const text = value === null ? "-" : key === "volume" ? props.volumeFormat(value) : props.priceFormat(value);
        return { field, text };
      })
    : [];
  const reason = picked && picked.close === null ? (picked.reason ?? "no bar") : null;

  // The read-out line: the candle pointed at, else the last one, with its change against the close before it.
  const shown = props.readoutLine ? (picked ?? bars[count - 1]) : undefined;
  const shownAt = picked ? index : count - 1;
  const before = shownAt === null || shownAt < 1 ? undefined : bars[shownAt - 1]?.close;
  const change = shown && shown.close !== null && before !== null && before !== undefined && before !== 0 ? (shown.close - before) / before : null;
  const lineTime = shown ? (props.timeFormat ? props.timeFormat(shown.t) : pointerTime(shown.t, shown.last, shown.bars).join(" / ")) : "";
  const lineWords = shown
    ? `${lineTime}. ${fields.map(([field, key]) => `${t(field)} ${shown[key] === null ? "-" : key === "volume" ? props.volumeFormat(shown[key] ?? 0) : props.priceFormat(shown[key] ?? 0)}`).join("; ")}${
        change === null ? "" : `; ${t("Change")} ${changeText(change)}`
      }`
    : "";

  return (
    <figure className={css.chart}>
      {shown ? (
        <p className={css.line} aria-hidden="true">
          <span className={css.muted}>{lineTime}</span>
          {fields.map(([field, key]) => (
            <span key={field} className={css.pair}>
              <span className={css.muted}>{t(field)}</span>
              <span className={css.value}>{shown[key] === null ? "-" : key === "volume" ? props.volumeFormat(shown[key] ?? 0) : props.priceFormat(shown[key] ?? 0)}</span>
            </span>
          ))}
          {change === null ? null : (
            <span className={css.pair}>
              <span className={css.muted}>{t("Change")}</span>
              <span className={css.value} data-way={change > 0 ? "up" : change < 0 ? "down" : "flat"}>
                {change === 0 ? null : <Icon name={change > 0 ? "arrowUp" : "arrowDown"} size={14} />}
                {changeText(change)}
              </span>
            </span>
          )}
        </p>
      ) : null}
      <div className={css.row}>
        <div className={css.yAxis} aria-hidden="true">
          <div className={css.ticks} style={{ height }}>
            {priceTicks.map((v) => (
              <span key={v} className={css.tick} style={{ top: `${y(v)}%` }}>
                {axisFormat(v)}
              </span>
            ))}
          </div>
          {withVolume ? (
            <div className={`${css.ticks} ${css.lower}`} style={{ height: volumeHeight }}>
              <span className={css.tick} style={{ top: "10%" }}>
                {axisFormat(most)}
              </span>
            </div>
          ) : null}
        </div>
        <div ref={area} className={css.plot}>
          <div role="img" aria-label={label}>
            <svg className={css.svg} style={{ height }} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              {priceTicks.map((v) => (
                <line key={v} x1="0" x2="100" y1={y(v)} y2={y(v)} className={css.grid} />
              ))}
              {bars.map((bar, i) => {
                if (bar.open === null || bar.close === null || bar.high === null || bar.low === null) {
                  return null;
                }
                const up = bar.close >= bar.open;
                const top = y(Math.max(bar.open, bar.close));
                const body = Math.max(0.4, y(Math.min(bar.open, bar.close)) - top);
                return (
                  <g key={bar.t} className={up ? css.up : css.down}>
                    <line x1={x(i)} x2={x(i)} y1={y(bar.high)} y2={top} className={css.wick} />
                    <line x1={x(i)} x2={x(i)} y1={top + body} y2={y(bar.low)} className={css.wick} />
                    <rect x={x(i) - slot * 0.35} y={top} width={slot * 0.7} height={body} className={css.body} />
                  </g>
                );
              })}
            </svg>
            {withVolume ? <svg className={`${css.svg} ${css.lower}`} style={{ height: volumeHeight }} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              <line x1="0" x2="100" y1="100" y2="100" className={css.grid} />
              {bars.map((bar, i) =>
                bar.volume === null ? null : (
                  <rect
                    key={bar.t}
                    x={x(i) - slot * 0.35}
                    y={100 - (bar.volume / most) * 90}
                    width={slot * 0.7}
                    height={(bar.volume / most) * 90}
                    className={css.volume}
                  />
                ),
              )}
            </svg> : null}
          </div>
          <ScrubControl
            index={index}
            handlers={handlers}
            control={control}
            count={count}
            name={`Values of ${props.name}`}
            valueText={props.readoutLine ? lineWords : picked ? head.join(", ") : NOTHING_PICKED}
          />
          {picked && index !== null ? (
            <>
              <span className={css.crosshair} style={{ insetInlineStart: `${x(index)}%` }} aria-hidden="true" />
              {/* The label takes the side of the plot the pointer is not on, so it never hides its own candle. */}
              {props.readoutLine ? null : <div className={css.readout} data-side={x(index) < 50 ? "end" : "start"} aria-hidden="true">
                {head.map((line) => (
                  <span key={line} className={css.muted}>
                    {line}
                  </span>
                ))}
                {readings.map((reading) => (
                  <span key={reading.field} className={css.pair}>
                    <span>{t(reading.field)}</span>
                    <span className={css.value}>{reading.text}</span>
                  </span>
                ))}
                {reason ? <span className={css.muted}>{reason}</span> : null}
              </div>}
            </>
          ) : null}
          <span className={css.hidden} aria-live="polite">
            {props.readoutLine ? (picked ? lineWords : "") : picked ? `${head.join(", ")}. ${readings.map((reading) => `${t(reading.field)} ${reading.text}`).join("; ")}${reason ? `. ${t(reason)}` : ""}` : ""}
          </span>
        </div>
      </div>
      <div className={css.xAxis} aria-hidden="true">
        {xTicks.map((t, i) => (
          <span key={`${i}:${t}`} className={css.xTick}>
            {xFormat(t)}
          </span>
        ))}
      </div>
      <figcaption className={css.key}>{t(withVolume ? "Hollow candle: closed at or above its open. Filled: closed below it. Bars under it: volume." : "Hollow candle: closed at or above its open. Filled: closed below it.")}</figcaption>
    </figure>
  );
}
