"use client";

import React, { useState } from "react";
import { Input, Button } from "@/components/ui";
import { ChevronDown, ChevronRight, ShieldAlert } from "lucide-react";

export interface RiskConfigValues {
  positionMode?: string;
  maxGrossLeverage?: number;
  maxAssetWeight?: number;
  stopLossPct?: number;
  takeProfitPct?: number;
  trailingStopPct?: number;
  maxDdPct?: number;
}

interface RiskFormProps {
  values: RiskConfigValues;
  onChange: (val: RiskConfigValues) => void;
}

export function RiskForm({ values, onChange }: RiskFormProps) {
  const [open, setOpen] = useState(false);

  const update = (key: keyof RiskConfigValues, val: any) => {
    onChange({
      ...values,
      [key]: val === "" ? undefined : val,
    });
  };

  return (
    <div className="rounded-lg border border-border bg-card/60 overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-muted-foreground hover:bg-muted/40 transition-colors"
      >
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-primary" />
          <span>Risk & Execution Controls</span>
        </div>
        {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
      </button>

      {open && (
        <div className="p-4 border-t border-border bg-card grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          <div className="w-full">
            <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1">
              Position Mode
            </label>
            <select
              value={values.positionMode || ""}
              onChange={(e) => update("positionMode", e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
            >
              <option value="">Default (From Profile)</option>
              <option value="long_only">Long Only</option>
              <option value="short_only">Short Only</option>
              <option value="long_short">Long & Short</option>
            </select>
          </div>

          <Input
            label="Max Gross Leverage"
            type="number"
            step="0.1"
            placeholder="e.g. 1.0"
            value={values.maxGrossLeverage ?? ""}
            onChange={(e) => update("maxGrossLeverage", parseFloat(e.target.value))}
          />

          <Input
            label="Max Asset Weight"
            type="number"
            step="0.05"
            placeholder="e.g. 0.25 (25%)"
            value={values.maxAssetWeight ?? ""}
            onChange={(e) => update("maxAssetWeight", parseFloat(e.target.value))}
          />

          <Input
            label="Stop Loss (%)"
            type="number"
            step="0.5"
            placeholder="e.g. 5"
            value={values.stopLossPct ?? ""}
            onChange={(e) => update("stopLossPct", parseFloat(e.target.value))}
          />

          <Input
            label="Take Profit (%)"
            type="number"
            step="0.5"
            placeholder="e.g. 15"
            value={values.takeProfitPct ?? ""}
            onChange={(e) => update("takeProfitPct", parseFloat(e.target.value))}
          />

          <Input
            label="Trailing Stop (%)"
            type="number"
            step="0.5"
            placeholder="e.g. 4"
            value={values.trailingStopPct ?? ""}
            onChange={(e) => update("trailingStopPct", parseFloat(e.target.value))}
          />

          <Input
            label="Max Portfolio Drawdown (%)"
            type="number"
            step="1"
            placeholder="e.g. 20"
            value={values.maxDdPct ?? ""}
            onChange={(e) => update("maxDdPct", parseFloat(e.target.value))}
          />
        </div>
      )}
    </div>
  );
}
