"use client";

import React from "react";
import { Button } from "@/components/ui";

interface PreviewTableProps {
  columns?: string[];
  rows?: any[][];
  limit: number;
  offset: number;
  total: number;
  onOffsetChange: (newOffset: number) => void;
}

export function PreviewTable({
  columns = [],
  rows = [],
  limit,
  offset,
  total,
  onOffsetChange,
}: PreviewTableProps) {
  const currentPage = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));

  return (
    <div className="space-y-4">
      <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border bg-muted/40 uppercase tracking-wider text-muted-foreground">
            <tr>
              {columns.map((col) => (
                <th key={col} className="px-4 py-3 font-semibold">
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border font-mono">
            {rows.length === 0 ? (
              <tr>
                <td colSpan={columns.length || 1} className="px-4 py-8 text-center text-muted-foreground">
                  No preview rows available.
                </td>
              </tr>
            ) : (
              rows.map((row, rIdx) => (
                <tr key={rIdx} className="hover:bg-muted/30 transition-colors">
                  {columns.map((_, cIdx) => (
                    <td key={cIdx} className="px-4 py-2.5 text-muted-foreground whitespace-nowrap">
                      {row[cIdx] !== undefined && row[cIdx] !== null ? String(row[cIdx]) : "-"}
                    </td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between text-xs text-muted-foreground px-1">
        <span>
          Showing rows {offset + 1} - {Math.min(total, offset + rows.length)} of {total.toLocaleString()}
        </span>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={offset <= 0}
            onClick={() => onOffsetChange(Math.max(0, offset - limit))}
          >
            Previous
          </Button>
          <span className="font-medium text-foreground px-2">
            Page {currentPage} of {totalPages}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={offset + limit >= total}
            onClick={() => onOffsetChange(offset + limit)}
          >
            Next
          </Button>
        </div>
      </div>
    </div>
  );
}
