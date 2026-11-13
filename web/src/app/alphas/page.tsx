"use client";

import React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Card, Button, Badge } from "@/components/ui";
import { Cpu, Play, AlertTriangle, FileCode, Tag, Clock } from "lucide-react";
import type { VtAlphasListV1 } from "@/lib/types.gen";

export default function AlphasCatalogPage() {
  const { data, isLoading } = useQuery<{ ok: boolean; data: VtAlphasListV1["data"] }>({
    queryKey: ["alphas"],
    queryFn: async () => {
      const res = await fetch("/api/alphas");
      return res.json();
    },
  });

  const alphas = data?.data?.items || [];
  const errors = data?.data?.errors || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            Alphas Strategy Catalog
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Registered vectorized quantitative alphas, parameter specifications, and lookback requirements.
          </p>
        </div>
      </div>

      {/* Errors Banner if any strategy failed to import */}
      {errors.length > 0 && (
        <div className="rounded-xl border border-destructive/40 bg-destructive/10 p-4 space-y-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-destructive">
            <AlertTriangle className="h-4 w-4" />
            <span>Strategy Import Errors ({errors.length})</span>
          </div>
          <ul className="divide-y divide-destructive/20 text-xs font-mono text-destructive">
            {errors.map((err, idx) => (
              <li key={idx} className="py-1.5 flex justify-between">
                <span>{err.file}</span>
                <span>{err.message}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Alphas Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {alphas.map((alpha) => (
          <Card key={alpha.name} className="flex flex-col justify-between space-y-4">
            <div className="space-y-3">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
                    <Cpu className="h-4 w-4" />
                  </div>
                  <div>
                    <h3 className="font-mono font-bold text-base text-foreground">
                      {alpha.name}
                    </h3>
                    <p className="text-[11px] text-muted-foreground flex items-center gap-1.5">
                      <FileCode className="h-3 w-3" /> {alpha.source_file || "builtin"}
                    </p>
                  </div>
                </div>

                {alpha.lookback !== null && (
                  <Badge variant="secondary" className="gap-1 font-mono text-xs">
                    <Clock className="h-3 w-3" /> Lookback: {alpha.lookback}
                  </Badge>
                )}
              </div>

              <p className="text-xs text-muted-foreground leading-relaxed">
                {alpha.description}
              </p>

              {/* Tags */}
              {alpha.tags && alpha.tags.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {alpha.tags.map((t) => (
                    <span
                      key={t}
                      className="inline-flex items-center gap-1 rounded bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground"
                    >
                      <Tag className="h-2.5 w-2.5" />
                      {t}
                    </span>
                  ))}
                </div>
              )}

              {/* Parameters List */}
              <div className="rounded-lg border border-border bg-card/40 p-3 space-y-2">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Configurable Parameters
                </span>
                <div className="grid grid-cols-2 gap-2 text-xs font-mono">
                  {alpha.params.map((p) => (
                    <div key={p.name} className="flex items-center justify-between bg-muted/30 px-2 py-1 rounded">
                      <span className="text-foreground">{p.name}:</span>
                      <span className="text-primary font-bold">
                        {String(p.default)} <span className="text-[10px] text-muted-foreground">({p.type})</span>
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="pt-2 border-t border-border flex items-center justify-end">
              <Link href={`/backtest?alpha=${alpha.name}`}>
                <Button size="sm" className="gap-1.5 text-xs">
                  <Play className="h-3.5 w-3.5 fill-current" />
                  Backtest This Strategy
                </Button>
              </Link>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
