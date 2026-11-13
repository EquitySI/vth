"use client";

import React from "react";
import { Button } from "@/components/ui";
import { XCircle, Loader2 } from "lucide-react";

export interface ProgressBarProps {
  percent: number;
  label?: string;
  done?: number;
  total?: number;
  onCancel?: () => void;
  statusText?: string;
  isCancelled?: boolean;
  isError?: boolean;
}

export function ProgressBar({
  percent,
  label,
  done,
  total,
  onCancel,
  statusText,
  isCancelled,
  isError,
}: ProgressBarProps) {
  const safePercent = Math.min(100, Math.max(0, percent || 0));

  return (
    <div className="w-full rounded-lg border border-border bg-card p-4 shadow-sm">
      <div className="flex items-center justify-between text-xs font-medium text-muted-foreground mb-2">
        <div className="flex items-center gap-2">
          {!isCancelled && !isError && safePercent < 100 && (
            <Loader2 className="h-4 w-4 animate-spin text-primary" />
          )}
          <span className="font-semibold text-foreground">
            {isCancelled
              ? "Cancelled"
              : isError
              ? "Failed"
              : safePercent >= 100
              ? "Complete"
              : statusText || "Running..."}
          </span>
          {label && <span className="text-muted-foreground">({label})</span>}
        </div>
        <div className="flex items-center gap-3">
          {done !== undefined && total !== undefined && (
            <span>
              {done} / {total}
            </span>
          )}
          <span className="font-mono font-bold text-foreground">
            {safePercent.toFixed(1)}%
          </span>
          {onCancel && safePercent < 100 && !isCancelled && !isError && (
            <Button
              variant="outline"
              size="sm"
              onClick={onCancel}
              className="text-xs h-7 px-2 gap-1 text-destructive hover:bg-destructive/10 border-destructive/30"
            >
              <XCircle className="h-3.5 w-3.5" />
              Cancel
            </Button>
          )}
        </div>
      </div>

      <div
        role="progressbar"
        aria-valuenow={safePercent}
        aria-valuemin={0}
        aria-valuemax={100}
        className="h-2 w-full overflow-hidden rounded-full bg-muted"
      >
        <div
          className={`h-full transition-all duration-300 ease-out rounded-full ${
            isCancelled
              ? "bg-amber-500"
              : isError
              ? "bg-destructive"
              : safePercent >= 100
              ? "bg-emerald-500"
              : "bg-primary"
          }`}
          style={{ width: `${safePercent}%` }}
        />
      </div>
    </div>
  );
}
