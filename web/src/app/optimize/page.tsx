"use client";

import React, { useState, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { Card, Button, Input, Badge } from "@/components/ui";
import { GridBuilder, GridParamConfig } from "@/components/forms/GridBuilder";
import { StepsTable } from "@/components/tables/StepsTable";
import { ParameterHeatmap } from "@/components/charts/ParameterHeatmap";
import { ProgressBar } from "@/components/progress/ProgressBar";
import {
  Play,
  Sliders,
  AlertTriangle,
  Flame,
  CheckCircle2,
  TrendingUp,
} from "lucide-react";
import type {
  VtAlphasListV1,
  VtProfilesListV1,
  VtDataListV1,
  VtOptimizeV1,
} from "@/lib/types.gen";

export default function OptimizePage() {
  const { data: alphasData } = useQuery<{ ok: boolean; data: VtAlphasListV1["data"] }>({
    queryKey: ["alphas"],
    queryFn: () => fetch("/api/alphas").then((r) => r.json()),
  });

  const { data: profilesData } = useQuery<{ ok: boolean; data: VtProfilesListV1["data"] }>({
    queryKey: ["profiles"],
    queryFn: () => fetch("/api/profiles").then((r) => r.json()),
  });

  const { data: dataFiles } = useQuery<{ ok: boolean; data: { files: string[] } }>({
    queryKey: ["dataFiles"],
    queryFn: () => fetch("/api/data").then((r) => r.json()),
  });

  const alphas = alphasData?.data?.items || [];
  const profiles = profilesData?.data?.items || [];
  const files = dataFiles?.data?.files || ["data/sample_crypto_panel.parquet"];

  // Sweep Form State
  const [selectedAlphaName, setSelectedAlphaName] = useState<string>("trend_atr");
  const [selectedProfile, setSelectedProfile] = useState<string>("binance_spot");
  const [selectedData, setSelectedData] = useState<string>(files[0] || "data/sample_crypto_panel.parquet");
  const [gridConfig, setGridConfig] = useState<Record<string, GridParamConfig>>({});
  const [constraint, setConstraint] = useState<string>("");
  const [objective, setObjective] = useState<string>("sharpe_ratio");
  const [minTrades, setMinTrades] = useState<number>(10);
  const [splitMode, setSplitMode] = useState<"fraction" | "date" | "none">("fraction");
  const [splitFrac, setSplitFrac] = useState<number>(0.3);
  const [splitDate, setSplitDate] = useState<string>("");
  const [jobsCount, setJobsCount] = useState<number>(1);

  const currentAlpha = alphas.find((a) => a.name === selectedAlphaName);

  // Initialize grid when alpha changes
  useEffect(() => {
    if (currentAlpha?.params) {
      const initialGrid: Record<string, GridParamConfig> = {};
      currentAlpha.params.forEach((p, idx) => {
        if (p.type === "int" || p.type === "float") {
          if (idx === 0) {
            initialGrid[p.name] = { mode: "list", listVal: "8, 12, 16, 20" };
          } else if (idx === 1) {
            initialGrid[p.name] = { mode: "list", listVal: "20, 26, 32" };
          } else {
            initialGrid[p.name] = { mode: "fixed", fixedVal: String(p.default) };
          }
        } else {
          initialGrid[p.name] = { mode: "fixed", fixedVal: String(p.default) };
        }
      });
      setGridConfig(initialGrid);
    }
  }, [selectedAlphaName, currentAlpha]);

  // Job execution state
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [progressPercent, setProgressPercent] = useState<number>(0);
  const [progressLabel, setProgressLabel] = useState<string>("");
  const [isCancelled, setIsCancelled] = useState<boolean>(false);
  const [jobError, setJobError] = useState<string | null>(null);
  const [result, setResult] = useState<VtOptimizeV1["data"] | null>(null);

  useEffect(() => {
    if (!activeJobId) return;

    const eventSource = new EventSource(`/api/jobs/${activeJobId}/events`);

    eventSource.onmessage = (e) => {
      try {
        const evt = JSON.parse(e.data);
        if (evt.event === "progress") {
          setProgressPercent(evt.percent);
          if (evt.label) setProgressLabel(evt.label);
        } else if (evt.event === "result") {
          setProgressPercent(100);
          setResult(evt.data);
          eventSource.close();
        } else if (evt.event === "cancelled") {
          setIsCancelled(true);
          eventSource.close();
        } else if (evt.event === "error") {
          setJobError(evt.error?.message || "Optimization failed");
          eventSource.close();
        }
      } catch {}
    };

    eventSource.onerror = () => {
      eventSource.close();
    };

    return () => {
      eventSource.close();
    };
  }, [activeJobId]);

  const handleStartOptimize = async () => {
    setResult(null);
    setJobError(null);
    setIsCancelled(false);
    setProgressPercent(0);
    setProgressLabel("Evaluating parameter combinations...");

    // Format grid parameters for CLI
    const formattedGrid: Record<string, string> = {};
    for (const [key, cfg] of Object.entries(gridConfig)) {
      if (cfg.mode === "fixed" && cfg.fixedVal !== undefined) {
        formattedGrid[key] = cfg.fixedVal;
      } else if (cfg.mode === "list" && cfg.listVal) {
        formattedGrid[key] = cfg.listVal;
      } else if (cfg.mode === "range") {
        formattedGrid[key] = `${cfg.rangeStart || 0}:${cfg.rangeEnd || 10}:${cfg.rangeStep || 1}`;
      }
    }

    const payload = {
      alpha: selectedAlphaName,
      profile: selectedProfile,
      data: selectedData,
      grid: formattedGrid,
      constraint: constraint.trim() || undefined,
      objective,
      minTrades,
      noSplit: splitMode === "none",
      splitFrac: splitMode === "fraction" ? splitFrac : undefined,
      splitDate: splitMode === "date" ? splitDate : undefined,
      jobs: jobsCount,
    };

    try {
      const res = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "optimize", request: payload }),
      });
      const data = await res.json();
      if (!data.ok) {
        setJobError(data.error?.message || "Failed to start optimization");
      } else {
        setActiveJobId(data.data.id);
      }
    } catch (err: any) {
      setJobError(err.message);
    }
  };

  const handleCancel = async () => {
    if (!activeJobId) return;
    await fetch(`/api/jobs/${activeJobId}`, { method: "DELETE" });
    setIsCancelled(true);
  };

  const overfit = result?.overfit;

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            Parameter Optimization
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Multi-parameter grid sweep with in-sample/out-of-sample temporal split and overfit detection.
          </p>
        </div>
      </div>

      {/* Grid Configuration Card */}
      <Card className="space-y-5">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1">
              Alpha Strategy
            </label>
            <select
              value={selectedAlphaName}
              onChange={(e) => setSelectedAlphaName(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              {alphas.map((a) => (
                <option key={a.name} value={a.name}>
                  {a.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1">
              Market Profile
            </label>
            <select
              value={selectedProfile}
              onChange={(e) => setSelectedProfile(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              {profiles.map((p) => (
                <option key={p.market_id} value={p.market_id}>
                  {p.market_id} ({p.currency})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1">
              Data Panel
            </label>
            <select
              value={selectedData}
              onChange={(e) => setSelectedData(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              {files.map((f) => (
                <option key={f} value={f}>
                  {f}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Grid Builder Component */}
        <GridBuilder
          params={(currentAlpha?.params as any) || []}
          grid={gridConfig}
          constraint={constraint}
          onChange={setGridConfig}
          onConstraintChange={setConstraint}
        />

        {/* Objective & Temporal Split Controls */}
        <div className="border-t border-border pt-4 grid grid-cols-1 md:grid-cols-4 gap-4">
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1">
              Optimization Objective
            </label>
            <select
              value={objective}
              onChange={(e) => setObjective(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="sharpe_ratio">Sharpe Ratio</option>
              <option value="sortino_ratio">Sortino Ratio</option>
              <option value="calmar_ratio">Calmar Ratio</option>
              <option value="cagr">CAGR</option>
              <option value="total_return">Total Return</option>
              <option value="profit_factor">Profit Factor</option>
            </select>
          </div>

          <Input
            label="Min Trades Threshold"
            type="number"
            value={minTrades}
            onChange={(e) => setMinTrades(parseInt(e.target.value, 10))}
          />

          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1">
              Train / Test Split
            </label>
            <select
              value={splitMode}
              onChange={(e) => setSplitMode(e.target.value as any)}
              className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="fraction">Fraction (Default: 30% Test)</option>
              <option value="date">Specific Test Start Date</option>
              <option value="none">Off (In-Sample Only)</option>
            </select>
          </div>

          {splitMode === "fraction" && (
            <Input
              label="Test Fraction"
              type="number"
              step="0.05"
              value={splitFrac}
              onChange={(e) => setSplitFrac(parseFloat(e.target.value))}
            />
          )}

          {splitMode === "date" && (
            <Input
              label="Test Start Date"
              type="date"
              value={splitDate}
              onChange={(e) => setSplitDate(e.target.value)}
            />
          )}

          {splitMode === "none" && (
            <div className="pt-6">
              <Badge variant="warning">In-Sample Only</Badge>
            </div>
          )}
        </div>

        <div className="flex items-center justify-between border-t border-border pt-4">
          <div className="flex items-center gap-3">
            <span className="text-xs text-muted-foreground font-mono">
              Worker processes: {jobsCount}
            </span>
          </div>

          <Button
            size="md"
            onClick={handleStartOptimize}
            disabled={activeJobId !== null && progressPercent < 100 && !isCancelled && !jobError}
            className="gap-2 px-6 bg-emerald-600 hover:bg-emerald-700 text-white"
          >
            <Play className="h-4 w-4 fill-current" />
            Launch Parameter Sweep
          </Button>
        </div>
      </Card>

      {/* Progress Bar */}
      {activeJobId && (
        <ProgressBar
          percent={progressPercent}
          label={progressLabel}
          onCancel={handleCancel}
          isCancelled={isCancelled}
          isError={Boolean(jobError)}
          statusText="Evaluating grid combinations..."
        />
      )}

      {jobError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-4 text-xs text-destructive flex items-start gap-3">
          <AlertTriangle className="h-5 w-5 shrink-0" />
          <div>
            <p className="font-semibold">Optimization Execution Error</p>
            <p className="mt-1">{jobError}</p>
          </div>
        </div>
      )}

      {/* Results Section */}
      {result && (
        <div className="space-y-6 pt-2">
          {/* Overfitting Block */}
          {overfit && (
            <Card className="space-y-3">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-2">
                  <Flame className="h-4 w-4 text-amber-500" />
                  Overfitting & Generalization Diagnostics
                </h4>
                {overfit.warning ? (
                  <Badge variant="danger">High Overfit Risk</Badge>
                ) : (
                  <Badge variant="success">Generalization Sound</Badge>
                )}
              </div>

              {overfit.warning && (
                <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-500 flex items-start gap-2">
                  <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{overfit.warning}</span>
                </div>
              )}

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                <div className="rounded-lg border border-border bg-card/40 p-3">
                  <span className="text-muted-foreground block">Rank Correlation:</span>
                  <span className="font-mono text-sm font-bold text-foreground">
                    {overfit.rank_correlation !== null && overfit.rank_correlation !== undefined
                      ? overfit.rank_correlation.toFixed(2)
                      : "-"}
                  </span>
                </div>

                <div className="rounded-lg border border-border bg-card/40 p-3">
                  <span className="text-muted-foreground block">Best Train {result.objective}:</span>
                  <span className="font-mono text-sm font-bold text-primary">
                    {overfit.best_train !== null && overfit.best_train !== undefined
                      ? overfit.best_train.toFixed(2)
                      : "-"}
                  </span>
                </div>

                <div className="rounded-lg border border-border bg-card/40 p-3">
                  <span className="text-muted-foreground block">Best Test {result.objective}:</span>
                  <span className="font-mono text-sm font-bold text-emerald-500">
                    {overfit.best_test !== null && overfit.best_test !== undefined
                      ? overfit.best_test.toFixed(2)
                      : "-"}
                  </span>
                </div>

                <div className="rounded-lg border border-border bg-card/40 p-3">
                  <span className="text-muted-foreground block">Test Percentile of Best:</span>
                  <span className="font-mono text-sm font-bold text-foreground">
                    {overfit.test_percentile_of_best !== null &&
                    overfit.test_percentile_of_best !== undefined
                      ? `${(overfit.test_percentile_of_best * 100).toFixed(1)}%`
                      : "-"}
                  </span>
                </div>
              </div>
            </Card>
          )}

          {/* Parameter Heatmap */}
          <ParameterHeatmap steps={result.steps} objective={result.objective} />

          {/* Steps Performance Ranking Table */}
          <Card>
            <StepsTable
              steps={result.steps}
              inSampleOnly={Boolean(result.in_sample_only)}
            />
          </Card>
        </div>
      )}
    </div>
  );
}
