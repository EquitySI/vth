"use client";

import React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Card, Button, Badge } from "@/components/ui";
import { RunsTable } from "@/components/tables/RunsTable";
import {
  LineChart,
  Sliders,
  FolderGit2,
  Database,
  ArrowRight,
  TrendingUp,
  Cpu,
  Layers,
} from "lucide-react";
import type { VtRunsListV1, VtAlphasListV1, VtDataListV1 } from "@/lib/types.gen";

export default function OverviewPage() {
  const { data: runsData } = useQuery<{ ok: boolean; data: VtRunsListV1["data"] }>({
    queryKey: ["runs", "recent"],
    queryFn: async () => {
      const res = await fetch("/api/runs?pageSize=5");
      return res.json();
    },
  });

  const { data: alphasData } = useQuery<{ ok: boolean; data: VtAlphasListV1["data"] }>({
    queryKey: ["alphas"],
    queryFn: async () => {
      const res = await fetch("/api/alphas");
      return res.json();
    },
  });

  const { data: datasetsData } = useQuery<{ ok: boolean; data: VtDataListV1["data"] }>({
    queryKey: ["datasets"],
    queryFn: async () => {
      const res = await fetch("/api/datasets");
      return res.json();
    },
  });

  const recentItems = runsData?.data?.items || [];
  const alphaCount = alphasData?.data?.items?.length || 0;
  const datasetCount = datasetsData?.data?.items?.length || 0;
  const totalRuns = runsData?.data?.total || 0;

  return (
    <div className="space-y-8">
      {/* Hero / Quick Launch Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-border pb-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">
            Research Dashboard
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Simulate, backtest, and optimize quantitative alphas with zero look-ahead bias.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Link href="/backtest">
            <Button className="gap-2 shadow-sm">
              <LineChart className="h-4 w-4" />
              New Backtest
            </Button>
          </Link>
          <Link href="/optimize">
            <Button variant="outline" className="gap-2">
              <Sliders className="h-4 w-4 text-emerald-500" />
              Parameter Sweep
            </Button>
          </Link>
        </div>
      </div>

      {/* Metric & Stat Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card className="flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Stored Runs
            </p>
            <p className="text-2xl font-bold font-mono text-foreground mt-1">
              {totalRuns}
            </p>
            <p className="text-xs text-muted-foreground mt-0.5">In alpha.sqlite3</p>
          </div>
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <FolderGit2 className="h-5 w-5" />
          </div>
        </Card>

        <Card className="flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Alphas Catalog
            </p>
            <p className="text-2xl font-bold font-mono text-foreground mt-1">
              {alphaCount}
            </p>
            <p className="text-xs text-muted-foreground mt-0.5">Vectorized strategies</p>
          </div>
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-purple-500/10 text-purple-500">
            <Cpu className="h-5 w-5" />
          </div>
        </Card>

        <Card className="flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Parquet Panels
            </p>
            <p className="text-2xl font-bold font-mono text-foreground mt-1">
              {datasetCount}
            </p>
            <p className="text-xs text-muted-foreground mt-0.5">Ready for backtesting</p>
          </div>
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-rose-500/10 text-rose-500">
            <Database className="h-5 w-5" />
          </div>
        </Card>

        <Card className="flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Market Profiles
            </p>
            <p className="text-2xl font-bold font-mono text-foreground mt-1">
              2 Active
            </p>
            <p className="text-xs text-muted-foreground mt-0.5">Binance Spot & LongShort</p>
          </div>
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-cyan-500/10 text-cyan-500">
            <Layers className="h-5 w-5" />
          </div>
        </Card>
      </div>

      {/* Quick Launch Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        <Link href="/backtest" className="block group">
          <Card className="h-full hover:border-primary/50 transition-all hover:shadow-md">
            <div className="flex items-center gap-3 mb-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-md bg-primary/10 text-primary">
                <LineChart className="h-5 w-5" />
              </div>
              <h3 className="font-semibold text-foreground group-hover:text-primary transition-colors">
                Run Single Backtest
              </h3>
            </div>
            <p className="text-xs text-muted-foreground leading-relaxed">
              Execute a strategy with realistic slippage, fee schedules, volume constraints, and full risk management rules.
            </p>
            <div className="mt-4 flex items-center text-xs font-medium text-primary gap-1">
              Launch Backtest <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-1" />
            </div>
          </Card>
        </Link>

        <Link href="/optimize" className="block group">
          <Card className="h-full hover:border-emerald-500/50 transition-all hover:shadow-md">
            <div className="flex items-center gap-3 mb-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-md bg-emerald-500/10 text-emerald-500">
                <Sliders className="h-5 w-5" />
              </div>
              <h3 className="font-semibold text-foreground group-hover:text-emerald-500 transition-colors">
                Sweep Parameters
              </h3>
            </div>
            <p className="text-xs text-muted-foreground leading-relaxed">
              Explore multi-dimensional parameter grids with train/test temporal splits to identify optimal regions and guard against overfitting.
            </p>
            <div className="mt-4 flex items-center text-xs font-medium text-emerald-500 gap-1">
              Start Sweep <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-1" />
            </div>
          </Card>
        </Link>

        <Link href="/datasets" className="block group">
          <Card className="h-full hover:border-rose-500/50 transition-all hover:shadow-md">
            <div className="flex items-center gap-3 mb-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-md bg-rose-500/10 text-rose-500">
                <Database className="h-5 w-5" />
              </div>
              <h3 className="font-semibold text-foreground group-hover:text-rose-500 transition-colors">
                Manage Datasets
              </h3>
            </div>
            <p className="text-xs text-muted-foreground leading-relaxed">
              Download public Binance klines, inspect column schemas and null counts, or preview raw OHLCV panel bars.
            </p>
            <div className="mt-4 flex items-center text-xs font-medium text-rose-500 gap-1">
              View Datasets <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-1" />
            </div>
          </Card>
        </Link>
      </div>

      {/* Recent Runs Table */}
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-foreground">
            Recent Simulation Runs
          </h2>
          <Link href="/runs" className="text-xs text-primary hover:underline font-medium">
            View all {totalRuns} runs &rarr;
          </Link>
        </div>
        <RunsTable
          items={recentItems}
          page={1}
          pageSize={5}
          total={totalRuns}
          onPageChange={() => {}}
        />
      </div>
    </div>
  );
}
