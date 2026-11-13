"use client";

import React, { useState, useMemo } from "react";
import type { VtOptimizeV1 } from "@/lib/types.gen";

interface ParameterHeatmapProps {
  steps?: VtOptimizeV1["data"]["steps"];
  objective?: string;
}

export function ParameterHeatmap({ steps = [], objective = "sharpe_ratio" }: ParameterHeatmapProps) {
  const paramNames = useMemo(() => {
    if (!steps || steps.length === 0) return [];
    const keys = new Set<string>();
    for (const step of steps) {
      if (step.params) {
        Object.keys(step.params).forEach((k) => keys.add(k));
      }
    }
    return Array.from(keys);
  }, [steps]);

  const [paramX, setParamX] = useState<string>(paramNames[0] || "");
  const [paramY, setParamY] = useState<string>(paramNames[1] || paramNames[0] || "");
  const [metricChoice, setMetricChoice] = useState<"train" | "test">("train");

  const xValues = useMemo(() => {
    if (!paramX) return [];
    const vals = new Set<any>();
    steps.forEach((s) => {
      if (s.params && s.params[paramX] !== undefined) vals.add(s.params[paramX]);
    });
    return Array.from(vals).sort((a, b) => (Number(a) || 0) - (Number(b) || 0));
  }, [steps, paramX]);

  const yValues = useMemo(() => {
    if (!paramY) return [];
    const vals = new Set<any>();
    steps.forEach((s) => {
      if (s.params && s.params[paramY] !== undefined) vals.add(s.params[paramY]);
    });
    return Array.from(vals).sort((a, b) => (Number(a) || 0) - (Number(b) || 0));
  }, [steps, paramY]);

  // Lookup map: `${valX}:${valY}` -> metric value
  const gridMap = useMemo(() => {
    const map = new Map<string, number | null>();
    steps.forEach((s) => {
      if (!s.params) return;
      const vx = s.params[paramX];
      const vy = s.params[paramY];
      const m = metricChoice === "test" ? s.test_metrics : s.metrics;
      const val = m ? (m as any)[objective] : null;
      map.set(`${vx}:${vy}`, typeof val === "number" ? val : null);
    });
    return map;
  }, [steps, paramX, paramY, metricChoice, objective]);

  const { minVal, maxVal } = useMemo(() => {
    let min = Infinity;
    let max = -Infinity;
    gridMap.forEach((v) => {
      if (v !== null) {
        if (v < min) min = v;
        if (v > max) max = v;
      }
    });
    return {
      minVal: min === Infinity ? 0 : min,
      maxVal: max === -Infinity ? 1 : max,
    };
  }, [gridMap]);

  if (paramNames.length < 2) {
    return (
      <div className="rounded-lg border border-border bg-card p-6 text-center text-xs text-muted-foreground">
        Parameter heatmap requires at least 2 distinct parameters in the sweep.
      </div>
    );
  }

  function getColor(val: number | null): string {
    if (val === null) return "rgba(100, 100, 100, 0.1)";
    const range = maxVal - minVal || 1;
    const ratio = Math.max(0, Math.min(1, (val - minVal) / range));
    // Color gradient from cold blue to warm emerald
    const hue = 210 - ratio * 70; // 210 (blue) to 140 (green)
    const lightness = 25 + ratio * 25;
    return `hsl(${hue}, 80%, ${lightness}%)`;
  }

  return (
    <div className="w-full rounded-xl border border-border bg-card p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4 mb-4">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Parameter Heatmap</h3>
          <p className="text-xs text-muted-foreground">
            Explore {objective} response across parameter grid
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1.5 text-xs">
            <span className="text-muted-foreground">X:</span>
            <select
              value={paramX}
              onChange={(e) => setParamX(e.target.value)}
              className="rounded-md border border-input bg-card px-2 py-1 text-xs text-foreground focus:outline-none"
            >
              {paramNames.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-1.5 text-xs">
            <span className="text-muted-foreground">Y:</span>
            <select
              value={paramY}
              onChange={(e) => setParamY(e.target.value)}
              className="rounded-md border border-input bg-card px-2 py-1 text-xs text-foreground focus:outline-none"
            >
              {paramNames.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center rounded-md border border-border bg-muted/40 p-0.5 text-xs">
            <button
              onClick={() => setMetricChoice("train")}
              className={`rounded px-2 py-0.5 font-medium transition-colors ${
                metricChoice === "train" ? "bg-card text-foreground shadow-xs" : "text-muted-foreground"
              }`}
            >
              Train
            </button>
            <button
              onClick={() => setMetricChoice("test")}
              className={`rounded px-2 py-0.5 font-medium transition-colors ${
                metricChoice === "test" ? "bg-card text-foreground shadow-xs" : "text-muted-foreground"
              }`}
            >
              Test
            </button>
          </div>
        </div>
      </div>

      <div className="overflow-x-auto">
        <div className="inline-block min-w-full">
          <div className="flex items-end">
            <div className="w-20 text-xs font-semibold text-muted-foreground pb-2 pr-2 text-right">
              {paramY} \ {paramX}
            </div>
            <div className="flex gap-1.5 pb-2">
              {xValues.map((vx) => (
                <div key={vx} className="w-16 text-center text-xs font-mono font-medium text-muted-foreground">
                  {vx}
                </div>
              ))}
            </div>
          </div>

          {yValues.map((vy) => (
            <div key={vy} className="flex items-center mb-1.5">
              <div className="w-20 pr-2 text-right text-xs font-mono font-medium text-muted-foreground">
                {vy}
              </div>
              <div className="flex gap-1.5">
                {xValues.map((vx) => {
                  const val = gridMap.get(`${vx}:${vy}`) ?? null;
                  return (
                    <div
                      key={`${vx}:${vy}`}
                      className="group relative flex h-12 w-16 items-center justify-center rounded-md border border-border/50 text-xs font-mono font-bold text-white transition-transform hover:scale-105"
                      style={{ backgroundColor: getColor(val) }}
                    >
                      {val !== null ? val.toFixed(2) : "-"}
                      <div className="pointer-events-none absolute bottom-full mb-1 hidden rounded-md bg-popover px-2 py-1 text-[10px] text-popover-foreground shadow-md group-hover:block whitespace-nowrap z-20">
                        {paramX}: {vx}, {paramY}: {vy}
                        <br />
                        {objective}: {val !== null ? val.toFixed(4) : "N/A"}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
