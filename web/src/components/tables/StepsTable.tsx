"use client";

import React from "react";
import { Badge } from "@/components/ui";
import type { VtOptimizeV1 } from "@/lib/types.gen";

interface StepsTableProps {
  steps: VtOptimizeV1["data"]["steps"];
  inSampleOnly?: boolean;
}

export function StepsTable({ steps = [], inSampleOnly = false }: StepsTableProps) {
  return (
    <div className="w-full space-y-3">
      <div className="flex items-center justify-between">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          Step Performance Ranking
        </h4>
        {inSampleOnly && (
          <Badge variant="warning">In-Sample Only (No Test Split)</Badge>
        )}
      </div>

      <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border bg-muted/40 uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-3 py-2.5 font-semibold">Rank</th>
              <th className="px-3 py-2.5 font-semibold">Parameters</th>
              <th className="px-3 py-2.5 font-semibold">Eligible</th>
              {/* Train Period Metrics */}
              <th className="px-3 py-2.5 font-semibold text-primary">Train Sharpe</th>
              <th className="px-3 py-2.5 font-semibold text-primary">Train CAGR</th>
              <th className="px-3 py-2.5 font-semibold text-primary">Train Return</th>
              <th className="px-3 py-2.5 font-semibold text-primary">Train MaxDD</th>
              <th className="px-3 py-2.5 font-semibold text-primary">Train Trades</th>
              {/* Test Period Metrics (hidden when inSampleOnly) */}
              {!inSampleOnly && (
                <>
                  <th className="px-3 py-2.5 font-semibold text-emerald-500 border-l border-border">
                    Test Sharpe
                  </th>
                  <th className="px-3 py-2.5 font-semibold text-emerald-500">Test CAGR</th>
                  <th className="px-3 py-2.5 font-semibold text-emerald-500">Test Return</th>
                  <th className="px-3 py-2.5 font-semibold text-emerald-500">Test MaxDD</th>
                  <th className="px-3 py-2.5 font-semibold text-emerald-500">Test Trades</th>
                </>
              )}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {steps.length === 0 ? (
              <tr>
                <td colSpan={inSampleOnly ? 8 : 13} className="px-4 py-8 text-center text-muted-foreground">
                  No steps recorded.
                </td>
              </tr>
            ) : (
              steps.map((s, idx) => {
                const tr = s.metrics || {};
                const te = s.test_metrics || {};

                return (
                  <tr key={s.idx ?? idx} className="hover:bg-muted/30 transition-colors">
                    <td className="px-3 py-2.5 font-mono font-bold text-foreground">
                      {s.rank !== null && s.rank !== undefined ? `#${s.rank}` : "-"}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-muted-foreground max-w-xs truncate">
                      {JSON.stringify(s.params || {})}
                    </td>
                    <td className="px-3 py-2.5">
                      <Badge variant={s.eligible ? "success" : "secondary"}>
                        {s.eligible ? "Yes" : "No"}
                      </Badge>
                    </td>

                    {/* Train metrics */}
                    <td className="px-3 py-2.5 font-mono font-medium">
                      {(tr as any).sharpe_ratio !== undefined && (tr as any).sharpe_ratio !== null
                        ? Number((tr as any).sharpe_ratio).toFixed(2)
                        : "-"}
                    </td>
                    <td className="px-3 py-2.5 font-mono">
                      {(tr as any).cagr !== undefined && (tr as any).cagr !== null
                        ? `${(Number((tr as any).cagr) * 100).toFixed(1)}%`
                        : "-"}
                    </td>
                    <td className="px-3 py-2.5 font-mono">
                      {(tr as any).total_return !== undefined && (tr as any).total_return !== null
                        ? `${(Number((tr as any).total_return) * 100).toFixed(1)}%`
                        : "-"}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-destructive">
                      {(tr as any).max_drawdown !== undefined && (tr as any).max_drawdown !== null
                        ? `${(Number((tr as any).max_drawdown) * 100).toFixed(1)}%`
                        : "-"}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-muted-foreground">
                      {(tr as any).trades ?? "-"}
                    </td>

                    {/* Test metrics */}
                    {!inSampleOnly && (
                      <>
                        <td className="px-3 py-2.5 font-mono font-medium border-l border-border text-emerald-500">
                          {(te as any).sharpe_ratio !== undefined && (te as any).sharpe_ratio !== null
                            ? Number((te as any).sharpe_ratio).toFixed(2)
                            : "-"}
                        </td>
                        <td className="px-3 py-2.5 font-mono">
                          {(te as any).cagr !== undefined && (te as any).cagr !== null
                            ? `${(Number((te as any).cagr) * 100).toFixed(1)}%`
                            : "-"}
                        </td>
                        <td className="px-3 py-2.5 font-mono">
                          {(te as any).total_return !== undefined && (te as any).total_return !== null
                            ? `${(Number((te as any).total_return) * 100).toFixed(1)}%`
                            : "-"}
                        </td>
                        <td className="px-3 py-2.5 font-mono text-destructive">
                          {(te as any).max_drawdown !== undefined && (te as any).max_drawdown !== null
                            ? `${(Number((te as any).max_drawdown) * 100).toFixed(1)}%`
                            : "-"}
                        </td>
                        <td className="px-3 py-2.5 font-mono text-muted-foreground">
                          {(te as any).trades ?? "-"}
                        </td>
                      </>
                    )}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
