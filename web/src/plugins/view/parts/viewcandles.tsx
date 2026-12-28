import { useT } from "../i18n";
import { PriceChart, type PriceBar } from "../../../design/primitives/pricechart";
import { formatAxis, formatValue, type ViewFormatSpec } from "../../../design/primitives/viewformat";
import { axisTime, HEIGHTS, type ChartHeight } from "./viewchartkit";

// CandleChart of a plugin's view (PLG-49): the host's price chart (hollow candle: closed at or above its open; filled: closed below it;
// the read-out line above it; arrows, Home and End read one candle) with an optional volume pane. More than 240 candles are drawn as
// 240 buckets: the first open, the last close, the highest high and the lowest low, and the volumes added, so no extreme is lost.
// The read-out then names the bucket's first and last time and how many candles it holds.

export interface ViewCandlesProps {
  label: string;
  /** In ms since the epoch, rising. */
  times: readonly number[];
  open: readonly number[];
  high: readonly number[];
  low: readonly number[];
  close: readonly number[];
  volume?: readonly number[] | undefined;
  format?: ViewFormatSpec | undefined;
  height?: ChartHeight | undefined;
  defaultPoint?: number | undefined;
}

const MAX_CANDLES = 240;

export function bucketCandles(props: Pick<ViewCandlesProps, "times" | "open" | "high" | "low" | "close" | "volume">, limit = MAX_CANDLES): PriceBar[] {
  const count = props.times.length;
  const size = Math.max(1, Math.ceil(count / limit));
  const out: PriceBar[] = [];
  for (let from = 0; from < count; from += size) {
    const to = Math.min(count, from + size);
    let high = -Infinity;
    let low = Infinity;
    let volume = 0;
    for (let i = from; i < to; i += 1) {
      high = Math.max(high, props.high[i] ?? -Infinity);
      low = Math.min(low, props.low[i] ?? Infinity);
      volume += props.volume?.[i] ?? 0;
    }
    out.push({
      t: props.times[from] ?? 0,
      ...(to - from > 1 ? { last: props.times[to - 1] ?? 0, bars: to - from } : {}),
      open: props.open[from] ?? null,
      high: Number.isFinite(high) ? high : null,
      low: Number.isFinite(low) ? low : null,
      close: props.close[to - 1] ?? null,
      volume: props.volume ? volume : null,
    });
  }
  return out;
}

export function ViewCandles(props: ViewCandlesProps) {
  const t = useT();
  const bars = bucketCandles(props);
  const span = (props.times[props.times.length - 1] ?? 0) - (props.times[0] ?? 0);
  const px = HEIGHTS[props.height ?? "md"];
  const last = props.close[props.close.length - 1];
  const highest = Math.max(...props.high);
  const lowest = Math.min(...props.low);
  const text = (n: number) => formatValue(n, props.format);
  const volumeFormat = { as: "number" as const, decimals: 0 };
  return (
    <PriceChart
      label={`${props.label}. ${t("{} candles. Last close {}, lowest {}, highest {}", String(props.times.length), last === undefined ? "-" : text(last), text(lowest), text(highest))}`}
      name={props.label}
      bars={bars}
      priceFormat={text}
      volumeFormat={(v) => formatValue(v, volumeFormat)}
      axisFormat={(v) => formatAxis(v, props.format, v >= lowest - (highest - lowest) && v <= highest + (highest - lowest) ? highest - lowest : undefined)}
      xFormat={(t) => axisTime(t, span)}
      height={px}
      volumeHeight={Math.round(px / 3)}
      volume={props.volume !== undefined}
      readoutLine
      defaultPoint={props.defaultPoint}
    />
  );
}
