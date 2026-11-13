"use client";

import React, { useEffect, useRef } from "react";
import { createChart, ColorType, IChartApi } from "lightweight-charts";

export interface DrawdownChartProps {
  data?: [string, number, number][]; // [datetime, equity, drawdown]
  height?: number;
}

export function DrawdownChart({ data = [], height = 180 }: DrawdownChartProps) {
  const chartContainerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    if (!chartContainerRef.current) return;

    const isDark = document.documentElement.classList.contains("dark") || true;

    const chart = createChart(chartContainerRef.current, {
      width: chartContainerRef.current.clientWidth,
      height,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: isDark ? "#a1a1aa" : "#71717a",
      },
      grid: {
        vertLines: { color: isDark ? "#27272a" : "#f4f4f5" },
        horzLines: { color: isDark ? "#27272a" : "#f4f4f5" },
      },
      timeScale: {
        borderColor: isDark ? "#27272a" : "#e4e4e7",
        timeVisible: true,
        secondsVisible: false,
      },
      rightPriceScale: {
        borderColor: isDark ? "#27272a" : "#e4e4e7",
      },
    });

    chartRef.current = chart;

    const areaSeries = chart.addAreaSeries({
      topColor: "rgba(239, 68, 68, 0.05)",
      bottomColor: "rgba(239, 68, 68, 0.4)",
      lineColor: "#ef4444",
      lineWidth: 2,
      priceFormat: {
        type: "percent",
      },
    });

    if (data && data.length > 0) {
      const formatted = data
        .map(([dt, , dd]) => {
          const time = Math.floor(new Date(dt).getTime() / 1000) as any;
          // dd is negative fraction or 0, convert to percentage e.g. -5.2%
          const value = (dd || 0) * 100;
          return { time, value };
        })
        .filter((d) => !isNaN(d.time) && typeof d.value === "number")
        .sort((a, b) => a.time - b.time);

      const deduped: { time: any; value: number }[] = [];
      for (const pt of formatted) {
        if (deduped.length === 0 || deduped[deduped.length - 1].time !== pt.time) {
          deduped.push(pt);
        }
      }
      areaSeries.setData(deduped);
    }

    chart.timeScale().fitContent();

    const handleResize = () => {
      if (chartContainerRef.current) {
        chart.applyOptions({ width: chartContainerRef.current.clientWidth });
      }
    };

    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      chart.remove();
    };
  }, [data, height]);

  return (
    <div className="w-full">
      <div className="flex items-center justify-between pb-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
        <span>Drawdown Underwater</span>
      </div>
      <div ref={chartContainerRef} className="w-full rounded-lg border border-border bg-card/50 overflow-hidden" />
    </div>
  );
}
