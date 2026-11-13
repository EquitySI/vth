"use client";

import React, { useMemo } from "react";
import { Input } from "@/components/ui";
import { AlphaParamSpec } from "./ParamForm";
import { Plus, Trash2 } from "lucide-react";

export interface GridParamConfig {
  mode: "fixed" | "list" | "range";
  fixedVal?: string;
  listVal?: string; // comma separated: 10,20,30
  rangeStart?: number;
  rangeEnd?: number;
  rangeStep?: number;
}

interface GridBuilderProps {
  params: AlphaParamSpec[];
  grid: Record<string, GridParamConfig>;
  constraint: string;
  onChange: (grid: Record<string, GridParamConfig>) => void;
  onConstraintChange: (c: string) => void;
}

export function GridBuilder({
  params = [],
  grid = {},
  constraint,
  onChange,
  onConstraintChange,
}: GridBuilderProps) {
  const updateParam = (name: string, partial: Partial<GridParamConfig>) => {
    const current = grid[name] || { mode: "fixed", fixedVal: "" };
    onChange({
      ...grid,
      [name]: { ...current, ...partial },
    });
  };

  // Live count of combinations
  const combinationCount = useMemo(() => {
    let total = 1;
    for (const p of params) {
      const cfg = grid[p.name] || { mode: "fixed", fixedVal: String(p.default) };
      if (cfg.mode === "fixed") {
        total *= 1;
      } else if (cfg.mode === "list") {
        const count = (cfg.listVal || "")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean).length;
        total *= Math.max(1, count);
      } else if (cfg.mode === "range") {
        const start = cfg.rangeStart ?? 0;
        const end = cfg.rangeEnd ?? 10;
        const step = cfg.rangeStep ?? 1;
        if (step > 0 && end >= start) {
          const steps = Math.floor((end - start) / step) + 1;
          total *= Math.max(1, steps);
        }
      }
    }
    return total;
  }, [params, grid]);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between pb-2 border-b border-border">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          Parameter Grid Definition
        </h4>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">Total Combinations:</span>
          <span className="font-mono text-sm font-bold text-primary">
            {combinationCount.toLocaleString()}
          </span>
        </div>
      </div>

      <div className="space-y-3">
        {params.map((p) => {
          const cfg = grid[p.name] || { mode: "fixed", fixedVal: String(p.default) };

          return (
            <div
              key={p.name}
              className="rounded-lg border border-border bg-card/60 p-3 space-y-3"
            >
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-foreground font-mono">
                    {p.name}
                  </span>
                  <span className="text-xs text-muted-foreground">({p.type})</span>
                </div>
                <div className="flex items-center gap-1 rounded-md border border-border bg-muted/40 p-0.5 text-xs">
                  {(["fixed", "list", "range"] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => updateParam(p.name, { mode: m })}
                      className={`rounded px-2.5 py-0.5 capitalize transition-colors ${
                        cfg.mode === m
                          ? "bg-card text-foreground font-semibold shadow-xs"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      {m}
                    </button>
                  ))}
                </div>
              </div>

              {cfg.mode === "fixed" && (
                <Input
                  placeholder={`Fixed value (default: ${p.default})`}
                  value={cfg.fixedVal !== undefined ? cfg.fixedVal : String(p.default)}
                  onChange={(e) => updateParam(p.name, { fixedVal: e.target.value })}
                />
              )}

              {cfg.mode === "list" && (
                <Input
                  placeholder="Comma-separated values, e.g. 10, 20, 30, 40"
                  value={cfg.listVal || ""}
                  onChange={(e) => updateParam(p.name, { listVal: e.target.value })}
                />
              )}

              {cfg.mode === "range" && (
                <div className="grid grid-cols-3 gap-2">
                  <Input
                    label="Start"
                    type="number"
                    value={cfg.rangeStart ?? ""}
                    onChange={(e) =>
                      updateParam(p.name, { rangeStart: parseFloat(e.target.value) })
                    }
                  />
                  <Input
                    label="End"
                    type="number"
                    value={cfg.rangeEnd ?? ""}
                    onChange={(e) =>
                      updateParam(p.name, { rangeEnd: parseFloat(e.target.value) })
                    }
                  />
                  <Input
                    label="Step"
                    type="number"
                    value={cfg.rangeStep ?? ""}
                    onChange={(e) =>
                      updateParam(p.name, { rangeStep: parseFloat(e.target.value) })
                    }
                  />
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="pt-2">
        <Input
          label="Combination Constraint (Optional Expression)"
          placeholder="e.g. fast_span < slow_span and atr_mult >= 1.5"
          value={constraint}
          onChange={(e) => onConstraintChange(e.target.value)}
        />
      </div>
    </div>
  );
}
