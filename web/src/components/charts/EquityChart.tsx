"use client";

import React, { useEffect, useRef } from "react";
import { createChart, ColorType, IChartApi, ISeriesApi } from "lightweight-charts";

export interface EquityPoint {
  datetime: string;
  equity: number;
  drawdown?: number;
}

export interface EquityChartProps {
  data?: [string, number, number][]; // [datetime, equity, drawdown]
  rawVariant?: [string, number, number][];
  benchmarkVariant?: [string, number, number][];
  height?: number;
}

export function EquityChart({
  data = [],
  rawVariant,
  benchmarkVariant,
  height = 340,
}: EquityChartProps) {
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

    // Main line (Managed / Main)
    const mainSeries = chart.addLineSeries({
      color: "#0284c7",
      lineWidth: 2,
      title: "Equity (Managed)",
    });

    if (data && data.length > 0) {
      const formatted = data
        .map(([dt, eq]) => {
          const time = Math.floor(new Date(dt).getTime() / 1000) as any;
          return { time, value: eq };
        })
        .filter((d) => !isNaN(d.time) && typeof d.value === "number")
        .sort((a, b) => a.time - b.time);

      // deduplicate timestamps
      const deduped: { time: any; value: number }[] = [];
      for (const pt of formatted) {
        if (deduped.length === 0 || deduped[deduped.length - 1].time !== pt.time) {
          deduped.push(pt);
        }
      }
      mainSeries.setData(deduped);
    }

    // Raw Variant (when comparing)
    if (rawVariant && rawVariant.length > 0) {
      const rawSeries = chart.addLineSeries({
        color: "#f59e0b",
        lineWidth: 1,
        lineStyle: 2, // Dashed
        title: "Raw",
      });
      const formatted = rawVariant
        .map(([dt, eq]) => ({ time: Math.floor(new Date(dt).getTime() / 1000) as any, value: eq }))
        .sort((a, b) => a.time - b.time);
      rawSeries.setData(formatted);
    }

    // Benchmark Variant
    if (benchmarkVariant && benchmarkVariant.length > 0) {
      const benchSeries = chart.addLineSeries({
        color: "#a855f7",
        lineWidth: 1,
        lineStyle: 1, // Dotted
        title: "Benchmark",
      });
      const formatted = benchmarkVariant
        .map(([dt, eq]) => ({ time: Math.floor(new Date(dt).getTime() / 1000) as any, value: eq }))
        .sort((a, b) => a.time - b.time);
      benchSeries.setData(formatted);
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
  }, [data, rawVariant, benchmarkVariant, height]);

  return (
    <div className="w-full">
      <div className="flex items-center justify-between pb-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
        <span>Equity Curve</span>
        <div className="flex items-center gap-3 lowercase font-normal">
          <span className="flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-[#0284c7]" /> Managed
          </span>
          {rawVariant && (
            <span className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-[#f59e0b]" /> Raw
            </span>
          )}
          {benchmarkVariant && (
            <span className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-[#a855f7]" /> Benchmark
            </span>
          )}
        </div>
      </div>
      <div ref={chartContainerRef} className="w-full rounded-lg border border-border bg-card/50 overflow-hidden" />
    </div>
  );
}
