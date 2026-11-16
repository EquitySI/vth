import {
  ColorType,
  createChart,
  type IChartApi,
  type LineData,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import { useResolvedTheme } from "../lib/theme";

export interface Line {
  name: string;
  color: string;
  times: string[];
  values: (number | null)[];
  area?: boolean;
  width?: 1 | 2 | 3 | 4;
}

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name);

/** ISO time to seconds; strictly increasing times only (the chart rejects duplicates). */
export function toLine(times: string[], values: (number | null)[]): LineData[] {
  const out: LineData[] = [];
  let last = -1;
  times.forEach((t, i) => {
    const v = values[i];
    const s = Math.floor(Date.parse(t) / 1000);
    if (v == null || !Number.isFinite(s) || s <= last) return;
    last = s;
    out.push({ time: s as UTCTimestamp, value: v });
  });
  return out;
}

export function Chart({ lines, height = 260, percent = false }: { lines: Line[]; height?: number; percent?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const theme = useResolvedTheme();

  useEffect(() => {
    if (!ref.current) return;
    const c = createChart(ref.current, {
      height,
      localization: percent ? { priceFormatter: (v: number) => `${(v * 100).toFixed(1)}%` } : undefined,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: css("--muted") || "#8b95a7",
      },
      grid: {
        vertLines: { color: css("--border") || "#2a3140" },
        horzLines: { color: css("--border") || "#2a3140" },
      },
      rightPriceScale: { borderColor: css("--border") || "#2a3140" },
      timeScale: { borderColor: css("--border") || "#2a3140", timeVisible: true },
    });
    chart.current = c;
    const resize = new ResizeObserver(() => c.applyOptions({ width: ref.current?.clientWidth }));
    resize.observe(ref.current);
    return () => {
      resize.disconnect();
      c.remove();
      chart.current = null;
    };
  }, [height, percent, theme]);

  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    const added = lines.map((line) => {
      const series = line.area
        ? c.addAreaSeries({
            lineColor: line.color,
            topColor: line.color + "55",
            bottomColor: line.color + "08",
            lineWidth: line.width ?? 2,
            title: line.name,
          })
        : c.addLineSeries({ color: line.color, lineWidth: line.width ?? 2, title: line.name });
      series.setData(toLine(line.times, line.values));
      return series;
    });
    c.timeScale().fitContent();
    return () => {
      // the chart effect cleans up first when the component unmounts, and a removed chart throws
      if (chart.current !== c) return;
      added.forEach((s) => c.removeSeries(s));
    };
  }, [lines, theme]);

  return <div ref={ref} className="w-full" />;
}
