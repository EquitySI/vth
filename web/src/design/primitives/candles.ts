import type { PriceBar } from "./pricechart";

// What the candle chart does to its data, apart from drawing: which bars are in view, how a zoom, a pan, a range and
// the arrow keys move that view, how a long series is thinned to what can be drawn, and the price axis (linear or log).

/** Most candles drawn at once: a longer series is bucketed (the first open, the last close, the extremes, the summed volume). */
export const MAX_DRAWN = 1000;
/** Fewest bars in view: a zoom stops here. */
export const MIN_VISIBLE = 5;

export interface Window {
  /** The first bar in view. */
  start: number;
  /** How many bars are in view. */
  count: number;
}

export const clampWindow = (view: Window, total: number): Window => {
  const count = Math.max(Math.min(MIN_VISIBLE, total), Math.min(total, Math.round(view.count)));
  return { count, start: Math.max(0, Math.min(total - count, Math.round(view.start))) };
};

export const fitWindow = (total: number): Window => ({ start: 0, count: total });

/** Zooms by `factor` (above 1 zooms in) keeping the bar under `anchor` (0 the left edge, 1 the right) where it is. */
export function zoomWindow(view: Window, total: number, factor: number, anchor = 0.5): Window {
  const count = Math.max(Math.min(MIN_VISIBLE, total), Math.min(total, view.count / factor));
  const under = view.start + view.count * anchor;
  return clampWindow({ count, start: under - count * anchor }, total);
}

/** Moves the view by `bars` (positive to later bars). */
export const panWindow = (view: Window, total: number, bars: number): Window => clampWindow({ ...view, start: view.start + bars }, total);

/** The view that ends at the last bar and reaches back `span` ms from it. */
export function rangeWindow(bars: readonly PriceBar[], span: number): Window {
  const total = bars.length;
  const last = bars[total - 1]?.t ?? 0;
  const first = bars.findIndex((bar) => bar.t >= last - span);
  return clampWindow({ start: first < 0 ? 0 : first, count: total - Math.max(0, first) }, total);
}

/** A series longer than `limit` as `limit` buckets or fewer; shorter ones come back as they are. */
export function thin(bars: readonly PriceBar[], limit = MAX_DRAWN): PriceBar[] {
  if (bars.length <= limit) {
    return [...bars];
  }
  const size = Math.ceil(bars.length / limit);
  const out: PriceBar[] = [];
  for (let from = 0; from < bars.length; from += size) {
    const part = bars.slice(from, from + size);
    const highs = part.flatMap((bar) => (bar.high === null ? [] : [bar.high]));
    const lows = part.flatMap((bar) => (bar.low === null ? [] : [bar.low]));
    const volumes = part.flatMap((bar) => (bar.volume === null ? [] : [bar.volume]));
    const first = part[0];
    const end = part[part.length - 1];
    out.push({
      t: first?.t ?? 0,
      last: end?.last ?? end?.t ?? 0,
      bars: part.reduce((sum, bar) => sum + (bar.bars ?? 1), 0),
      open: first?.open ?? null,
      high: highs.length > 0 ? Math.max(...highs) : null,
      low: lows.length > 0 ? Math.min(...lows) : null,
      close: end?.close ?? null,
      volume: volumes.length > 0 ? volumes.reduce((sum, value) => sum + value, 0) : null,
    });
  }
  return out;
}

export interface PriceScale {
  /** Where a price sits down the pane: 0 the top, 100 the bottom. */
  y: (price: number) => number;
  /** The price at a place down the pane. */
  price: (y: number) => number;
  ticks: number[];
}

/** The price axis over what is in view: linear, or log when every price is above zero. */
export function priceScale(view: readonly PriceBar[], log: boolean): PriceScale {
  const lows = view.flatMap((bar) => (bar.low === null ? [] : [bar.low]));
  const highs = view.flatMap((bar) => (bar.high === null ? [] : [bar.high]));
  const floor = lows.length > 0 ? Math.min(...lows) : 0;
  const ceiling = highs.length > 0 ? Math.max(...highs) : 1;
  const use = log && floor > 0;
  const map = (value: number) => (use ? Math.log(value) : value);
  const back = (value: number) => (use ? Math.exp(value) : value);
  const a = map(floor);
  const b = map(ceiling);
  const pad = (b - a || Math.abs(a) * 0.01 || 1) * 0.06;
  const v0 = a - pad;
  const v1 = b + pad;
  return {
    y: (price) => 100 - ((map(price) - v0) / (v1 - v0)) * 100,
    price: (y) => back(v0 + ((100 - y) / 100) * (v1 - v0)),
    ticks: [0, 0.25, 0.5, 0.75, 1].map((share) => back(v0 + (v1 - v0) * share)),
  };
}

export const canLog = (bars: readonly PriceBar[]): boolean => bars.every((bar) => bar.low === null || bar.low > 0);

/** The change of a bar's close against the one before it, as a fraction; null where there is none. */
export function changeAt(bars: readonly PriceBar[], index: number): number | null {
  const now = bars[index]?.close;
  const before = bars[index - 1]?.close;
  return now === null || now === undefined || before === null || before === undefined || before === 0 ? null : (now - before) / before;
}
