import { type CandlestickData, ColorType, createChart, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import { api, unwrap } from "../api/client";
import { useResolvedTheme } from "../lib/theme";

const css = (name: string, fallback: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;

/** Candlesticks of one symbol, thinned by the server to about 600 bars. With `interval` the bars
 * come from the OHLCV store (`symbol` is then an instrument such as BTCUSDT.PERP), otherwise
 * from the dataset. */
export function Candles({ dataset = "", symbol, interval, height = 340 }: { dataset?: string; symbol: string; interval?: string; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const theme = useResolvedTheme();
  useEffect(() => {
    if (!ref.current) return;
    const chart = createChart(ref.current, {
      height,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: css("--muted", "#8b95a7") },
      grid: { vertLines: { color: css("--border", "#2a3140") }, horzLines: { color: css("--border", "#2a3140") } },
      rightPriceScale: { borderColor: css("--border", "#2a3140") },
      timeScale: { timeVisible: true, borderColor: css("--border", "#2a3140") },
    });
    const series = chart.addCandlestickSeries();
    const resize = new ResizeObserver(() => chart.applyOptions({ width: ref.current?.clientWidth }));
    resize.observe(ref.current);
    let alive = true;
    const load = interval
      ? api.GET("/api/v1/ohlcv/bars", { params: { query: { instrument: symbol, interval, max_points: 600 } } })
      : api.GET("/api/v1/datasets/{dataset_id}/bars", {
          params: { path: { dataset_id: dataset }, query: { symbol, max_points: 600 } },
        });
    void unwrap(load).then((b) => {
      if (!alive) return;
      const bars = b as Record<string, (string | number)[]>;
      const data: CandlestickData[] = [];
      let last = -1;
      (bars.datetime ?? []).forEach((t, i) => {
        const time = Math.floor(Date.parse(String(t)) / 1000);
        if (time <= last) return;
        last = time;
        data.push({ time: time as UTCTimestamp, open: Number(bars.open![i]), high: Number(bars.high![i]), low: Number(bars.low![i]), close: Number(bars.close![i]) });
      });
      series.setData(data);
      chart.timeScale().fitContent();
    });
    return () => {
      alive = false;
      resize.disconnect();
      chart.remove();
    };
  }, [dataset, symbol, interval, height, theme]);
  return <div ref={ref} className="w-full" />;
}
