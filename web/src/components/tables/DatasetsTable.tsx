"use client";

import React from "react";
import Link from "next/link";
import { Badge, Button } from "@/components/ui";
import { RefreshCw, ArrowRight, Database } from "lucide-react";
import type { VtDataListV1 } from "@/lib/types.gen";

interface DatasetsTableProps {
  items: VtDataListV1["data"]["items"];
  onRefresh?: (name: string) => void;
  refreshingName?: string | null;
}

export function DatasetsTable({
  items = [],
  onRefresh,
  refreshingName,
}: DatasetsTableProps) {
  function formatBytes(bytes: number) {
    if (bytes === 0) return "0 B";
    const k = 1024;
    const sizes = ["B", "KB", "MB", "GB"];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${(bytes / Math.pow(k, i)).toFixed(1)} ${sizes[i]}`;
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-border bg-muted/40 text-xs uppercase tracking-wider text-muted-foreground">
          <tr>
            <th className="px-4 py-3 font-semibold">Dataset Name</th>
            <th className="px-4 py-3 font-semibold">Source</th>
            <th className="px-4 py-3 font-semibold">Symbols</th>
            <th className="px-4 py-3 font-semibold">Interval</th>
            <th className="px-4 py-3 font-semibold">Date Range</th>
            <th className="px-4 py-3 font-semibold">Rows</th>
            <th className="px-4 py-3 font-semibold">Size</th>
            <th className="px-4 py-3 font-semibold">Updated</th>
            <th className="px-4 py-3 text-right">Actions</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {items.length === 0 ? (
            <tr>
              <td colSpan={9} className="px-4 py-8 text-center text-xs text-muted-foreground">
                No datasets found in data/ directory. Use &quot;Download new data&quot; above to fetch from Binance.
              </td>
            </tr>
          ) : (
            items.map((item) => (
              <tr key={item.name} className="hover:bg-muted/30 transition-colors">
                <td className="px-4 py-3">
                  <Link
                    href={`/datasets/${item.name}`}
                    className="font-mono font-medium text-primary hover:underline flex items-center gap-2"
                  >
                    <Database className="h-3.5 w-3.5 text-muted-foreground" />
                    {item.name}
                  </Link>
                </td>
                <td className="px-4 py-3">
                  <Badge variant="secondary" className="capitalize">
                    {item.source}
                  </Badge>
                </td>
                <td className="px-4 py-3 font-mono text-xs">{item.symbols}</td>
                <td className="px-4 py-3 font-mono text-xs font-semibold">{item.interval}</td>
                <td className="px-4 py-3 text-xs text-muted-foreground whitespace-nowrap">
                  {new Date(item.start).toLocaleDateString()} -{" "}
                  {new Date(item.end).toLocaleDateString()}
                </td>
                <td className="px-4 py-3 font-mono text-xs">{item.rows.toLocaleString()}</td>
                <td className="px-4 py-3 font-mono text-xs text-muted-foreground">
                  {formatBytes(item.size_bytes)}
                </td>
                <td className="px-4 py-3 text-xs text-muted-foreground whitespace-nowrap">
                  {item.updated_at ? new Date(item.updated_at).toLocaleString() : "-"}
                </td>
                <td className="px-4 py-3 text-right">
                  <div className="flex items-center justify-end gap-2">
                    {item.refreshable && onRefresh && (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={refreshingName === item.name}
                        onClick={() => onRefresh(item.name)}
                        className="h-8 gap-1.5 text-xs"
                      >
                        <RefreshCw
                          className={`h-3.5 w-3.5 ${
                            refreshingName === item.name ? "animate-spin" : ""
                          }`}
                        />
                        Refresh
                      </Button>
                    )}
                    <Link href={`/datasets/${item.name}`}>
                      <Button variant="ghost" size="sm" className="h-8 text-xs gap-1">
                        Details
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Button>
                    </Link>
                  </div>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
