import { describe, expect, it } from "vitest";
import { canLog, changeAt, clampWindow, fitWindow, MAX_DRAWN, MIN_VISIBLE, panWindow, priceScale, rangeWindow, thin, zoomWindow } from "./candles";
import type { PriceBar } from "./pricechart";

const DAY = 86_400_000;
const series = (n: number, step = DAY): PriceBar[] =>
  Array.from({ length: n }, (_, i) => ({ t: i * step, open: 100 + i, high: 105 + i, low: 95 + i, close: 102 + i, volume: 10 }));

describe("the view of the candles", () => {
  it("zooms around the bar under the pointer and stops at the least and the most", () => {
    const view = zoomWindow(fitWindow(100), 100, 2, 0.5);
    expect(view).toEqual({ start: 25, count: 50 });
    expect(zoomWindow(view, 100, 1000)).toEqual({ start: 48, count: MIN_VISIBLE });
    expect(zoomWindow(view, 100, 0.001)).toEqual(fitWindow(100));
    expect(zoomWindow({ start: 0, count: 50 }, 100, 2, 0).start).toBe(0);
  });
  it("pans inside the series", () => {
    expect(panWindow({ start: 10, count: 20 }, 100, -50).start).toBe(0);
    expect(panWindow({ start: 10, count: 20 }, 100, 500).start).toBe(80);
  });
  it("keeps a view of a short series whole", () => {
    expect(clampWindow({ start: 5, count: 99 }, 3)).toEqual({ start: 0, count: 3 });
  });
  it("a range reaches back from the last bar", () => {
    expect(rangeWindow(series(100), 7 * DAY)).toEqual({ start: 92, count: 8 });
    expect(rangeWindow(series(100), 1 * DAY).count).toBe(MIN_VISIBLE);
    expect(rangeWindow(series(10), 500 * DAY)).toEqual(fitWindow(10));
  });
});

describe("thinning", () => {
  it("never draws more than the limit and keeps the extremes, the first open, the last close and the volume", () => {
    const long = series(2500);
    const out = thin(long);
    expect(out.length).toBeLessThanOrEqual(MAX_DRAWN);
    expect(out[0]?.open).toBe(100);
    expect(out[out.length - 1]?.close).toBe(102 + 2499);
    expect(Math.max(...out.map((bar) => bar.high ?? 0))).toBe(105 + 2499);
    expect(out.reduce((sum, bar) => sum + (bar.volume ?? 0), 0)).toBe(25_000);
    expect(out.reduce((sum, bar) => sum + (bar.bars ?? 1), 0)).toBe(2500);
  });
  it("leaves a short series as it is", () => {
    expect(thin(series(10))).toHaveLength(10);
  });
});

describe("the price axis", () => {
  it("maps a price down the pane and back, linear and log", () => {
    for (const log of [false, true]) {
      const scale = priceScale(series(20), log);
      expect(scale.price(scale.y(120))).toBeCloseTo(120, 6);
      expect(scale.y(95)).toBeGreaterThan(scale.y(124));
    }
  });
  it("log is for prices above zero only", () => {
    const bars = series(3);
    expect(canLog(bars)).toBe(true);
    expect(canLog(bars.map((bar) => ({ ...bar, low: 0 })))).toBe(false);
  });
  it("says the change against the bar before", () => {
    expect(changeAt(series(3), 0)).toBeNull();
    expect(changeAt(series(3), 1)).toBeCloseTo(1 / 102, 8);
  });
});
