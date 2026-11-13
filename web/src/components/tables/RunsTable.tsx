"use client";

import React from "react";
import Link from "next/link";
import { Badge, Button } from "@/components/ui";
import { ChevronRight, CheckCircle2, AlertCircle } from "lucide-react";
import type { VtRunsListV1 } from "@/lib/types.gen";

interface RunsTableProps {
  items: VtRunsListV1["data"]["items"];
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (newPage: number) => void;
}

export function RunsTable({
  items = [],
  page,
  pageSize,
  total,
  onPageChange,
}: RunsTableProps) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="w-full space-y-4">
      <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border bg-muted/40 text-xs uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-4 py-3 font-semibold">Run ID</th>
              <th className="px-4 py-3 font-semibold">Kind</th>
              <th className="px-4 py-3 font-semibold">Alpha</th>
              <th className="px-4 py-3 font-semibold">Profile</th>
              <th className="px-4 py-3 font-semibold">Combos</th>
              <th className="px-4 py-3 font-semibold">Best Objective</th>
              <th className="px-4 py-3 font-semibold">Checked</th>
              <th className="px-4 py-3 font-semibold">Created At</th>
              <th className="px-4 py-3 text-right"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {items.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-4 py-8 text-center text-xs text-muted-foreground">
                  No stored runs found matching current filters.
                </td>
              </tr>
            ) : (
              items.map((r) => {
                const kindBadge =
                  r.kind === "backtest"
                    ? "default"
                    : r.kind === "optimize"
                    ? "success"
                    : "warning";

                return (
                  <tr key={r.id} className="hover:bg-muted/30 transition-colors">
                    <td className="px-4 py-3 font-mono font-medium text-foreground">
                      <Link href={`/runs/${r.id}`} className="hover:underline text-primary">
                        {r.id.substring(0, 8)}
                      </Link>
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant={kindBadge}>{r.kind}</Badge>
                    </td>
                    <td className="px-4 py-3 font-medium text-foreground">{r.alpha}</td>
                    <td className="px-4 py-3 text-muted-foreground font-mono text-xs">{r.profile}</td>
                    <td className="px-4 py-3 font-mono text-xs text-muted-foreground">
                      {r.combinations || 1}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs font-semibold">
                      {r.best_objective !== null && r.best_objective !== undefined ? (
                        <span className={r.best_objective >= 0 ? "text-emerald-500" : "text-destructive"}>
                          {r.best_objective.toFixed(2)}
                          {r.objective ? ` (${r.objective})` : ""}
                        </span>
                      ) : (
                        <span className="text-muted-foreground">-</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {r.checked ? (
                        <span className="inline-flex items-center gap-1 text-xs text-emerald-500 font-medium">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Passed
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-xs text-amber-500 font-medium">
                          <AlertCircle className="h-3.5 w-3.5" /> Unchecked
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs text-muted-foreground whitespace-nowrap">
                      {new Date(r.created_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link href={`/runs/${r.id}`}>
                        <Button variant="ghost" size="sm" className="h-7 w-7 p-0">
                          <ChevronRight className="h-4 w-4" />
                        </Button>
                      </Link>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {totalPages > 1 && (
        <div className="flex items-center justify-between text-xs text-muted-foreground px-1">
          <span>
            Showing page {page} of {totalPages} ({total} total runs)
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1}
              onClick={() => onPageChange(page - 1)}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= totalPages}
              onClick={() => onPageChange(page + 1)}
            >
              Next
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
