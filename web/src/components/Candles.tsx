import { type CandlestickData, ColorType, createChart, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import { api, unwrap } from "../api/client";

/** Candlesticks of one symbol of a dataset (thinned by the server to about 600 bars). */
export function Candles({ dataset, symbol, height = 340 }: { dataset: string; symbol: string; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const chart = createChart(ref.current, {
      height,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#8b95a7" },
      grid: { vertLines: { color: "#2a3140" }, horzLines: { color: "#2a3140" } },
      timeScale: { timeVisible: true },
    });
    const series = chart.addCandlestickSeries();
    const resize = new ResizeObserver(() => chart.applyOptions({ width: ref.current?.clientWidth }));
    resize.observe(ref.current);
    let alive = true;
    void unwrap(
      api.GET("/api/v1/datasets/{dataset_id}/bars", {
        params: { path: { dataset_id: dataset }, query: { symbol, max_points: 600 } },
      }),
    ).then((b) => {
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
  }, [dataset, symbol, height]);
  return <div ref={ref} className="w-full" />;
}
