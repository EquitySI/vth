"use client";

import React from "react";

interface TradesTableProps {
  columns?: string[];
  records?: Record<string, any>[] | any[][];
}

export function TradesTable({ columns = [], records = [] }: TradesTableProps) {
  if (records.length === 0) {
    return (
      <div className="rounded-lg border border-border bg-card p-6 text-center text-xs text-muted-foreground">
        No trades found for this run or not yet exported.
      </div>
    );
  }

  // records can be array of objects or array of arrays
  const isArrayOfArrays = Array.isArray(records[0]);

  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
      <table className="w-full text-left text-xs">
        <thead className="border-b border-border bg-muted/40 uppercase tracking-wider text-muted-foreground">
          <tr>
            {columns.map((col) => (
              <th key={col} className="px-3 py-2.5 font-semibold">
                {col}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border font-mono">
          {records.slice(0, 100).map((row, idx) => (
            <tr key={idx} className="hover:bg-muted/30 transition-colors">
              {columns.map((col, cIdx) => {
                const val = isArrayOfArrays ? (row as any[])[cIdx] : (row as any)[col];
                return (
                  <td key={col} className="px-3 py-2 text-muted-foreground">
                    {val !== undefined && val !== null ? String(val) : "-"}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {records.length > 100 && (
        <div className="p-2 text-center text-xs text-muted-foreground border-t border-border">
          Showing first 100 of {records.length} trade records.
        </div>
      )}
    </div>
  );
}
