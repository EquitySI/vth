"use client";

import React, { useState, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { Card, Button, Input, Badge } from "@/components/ui";
import { ParamForm, AlphaParamSpec } from "@/components/forms/ParamForm";
import { RiskForm, RiskConfigValues } from "@/components/forms/RiskForm";
import { EquityChart } from "@/components/charts/EquityChart";
import { DrawdownChart } from "@/components/charts/DrawdownChart";
import { ProgressBar } from "@/components/progress/ProgressBar";
import { TradesTable } from "@/components/tables/TradesTable";
import {
  Play,
  RotateCcw,
  CheckCircle2,
  AlertTriangle,
  Info,
  Layers,
  ArrowRight,
  Download,
} from "lucide-react";
import type {
  VtAlphasListV1,
  VtProfilesListV1,
  VtDataListV1,
  VtBacktestV1,
} from "@/lib/types.gen";

export default function BacktestPage() {
  // Queries for form selects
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

  // Form State
  const [selectedAlphaName, setSelectedAlphaName] = useState<string>("sample_momentum");
  const [selectedProfile, setSelectedProfile] = useState<string>("binance_spot");
  const [selectedData, setSelectedData] = useState<string>(files[0] || "data/sample_crypto_panel.parquet");
  const [paramsValues, setParamsValues] = useState<Record<string, any>>({});
  const [initialCash, setInitialCash] = useState<number>(1000000000);
  const [fillMode, setFillMode] = useState<"next_open" | "next_close">("next_open");
  const [slippageBps, setSlippageBps] = useState<number>(5);
  const [riskValues, setRiskValues] = useState<RiskConfigValues>({});
  const [compare, setCompare] = useState<boolean>(false);
  const [benchmark, setBenchmark] = useState<string>("equal_weight");
  const [noCheck, setNoCheck] = useState<boolean>(false);

  // Active alpha spec
  const currentAlpha = alphas.find((a) => a.name === selectedAlphaName);

  // Update default params when alpha changes
  useEffect(() => {
    if (currentAlpha?.params) {
      const initial: Record<string, any> = {};
      currentAlpha.params.forEach((p) => {
        initial[p.name] = p.default;
      });
      setParamsValues(initial);
    }
  }, [selectedAlphaName, currentAlpha]);

  // Job execution state
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [progressPercent, setProgressPercent] = useState<number>(0);
  const [progressLabel, setProgressLabel] = useState<string>("");
  const [isCancelled, setIsCancelled] = useState<boolean>(false);
  const [jobError, setJobError] = useState<string | null>(null);
  const [result, setResult] = useState<VtBacktestV1["data"] | null>(null);
  const [tradesExport, setTradesExport] = useState<{ columns: string[]; records: any[] } | null>(null);
  const [loadingTrades, setLoadingTrades] = useState<boolean>(false);

  // Stream events from active job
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
          setJobError(evt.error?.message || "Execution failed");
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

  const handleStartBacktest = async () => {
    setResult(null);
    setJobError(null);
    setIsCancelled(false);
    setProgressPercent(0);
    setProgressLabel("Initializing...");
    setTradesExport(null);

    const payload = {
      alpha: selectedAlphaName,
      profile: selectedProfile,
      data: selectedData,
      params: paramsValues,
      cash: initialCash,
      fillAt: fillMode,
      slippageBps,
      risk: riskValues,
      compare,
      benchmark: compare ? benchmark : undefined,
      noCheck,
    };

    try {
      const res = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "backtest", request: payload }),
      });
      const data = await res.json();
      if (!data.ok) {
        setJobError(data.error?.message || "Failed to start job");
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

  const handleLoadTrades = async () => {
    if (!result?.run_id) return;
    setLoadingTrades(true);
    try {
      const res = await fetch(`/api/runs/${result.run_id}/export?what=trades&format=json`);
      const json = await res.json();
      if (json.ok) {
        setTradesExport({
          columns: json.data.columns || ["datetime", "symbol", "side", "qty", "price"],
          records: json.data.records || [],
        });
      }
    } finally {
      setLoadingTrades(false);
    }
  };

  const metrics = result?.metrics;
  const diagnostics = result?.diagnostics;

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            Backtest Simulation
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Configure strategy parameters, execution mechanics, and risk constraints.
          </p>
        </div>
      </div>

      {/* Configuration Form Card */}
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

        {/* Generated Alpha Parameters */}
        <div className="border-t border-border pt-4">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-3">
            Strategy Parameters ({selectedAlphaName})
          </h4>
          <ParamForm
            params={(currentAlpha?.params as AlphaParamSpec[]) || []}
            values={paramsValues}
            onChange={setParamsValues}
          />
        </div>

        {/* Execution & Slippage */}
        <div className="border-t border-border pt-4 grid grid-cols-1 md:grid-cols-4 gap-4">
          <Input
            label="Initial Cash"
            type="number"
            value={initialCash}
            onChange={(e) => setInitialCash(parseFloat(e.target.value))}
          />
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1">
              Fill Mode
            </label>
            <select
              value={fillMode}
              onChange={(e) => setFillMode(e.target.value as any)}
              className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="next_open">Next Open (Realistic)</option>
              <option value="next_close">Next Close</option>
            </select>
          </div>
          <Input
            label="Slippage (bps)"
            type="number"
            value={slippageBps}
            onChange={(e) => setSlippageBps(parseFloat(e.target.value))}
          />
          <div className="flex items-center gap-4 pt-5">
            <label className="flex items-center gap-2 text-xs font-semibold text-foreground cursor-pointer">
              <input
                type="checkbox"
                checked={compare}
                onChange={(e) => setCompare(e.target.checked)}
                className="h-4 w-4 rounded border-border text-primary"
              />
              Compare vs Raw & Benchmark
            </label>
          </div>
        </div>

        {/* Collapsible Risk Settings */}
        <RiskForm values={riskValues} onChange={setRiskValues} />

        {/* Action Controls */}
        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border pt-4">
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-xs text-muted-foreground cursor-pointer">
              <input
                type="checkbox"
                checked={noCheck}
                onChange={(e) => setNoCheck(e.target.checked)}
                className="h-4 w-4 rounded border-border text-primary"
              />
              Skip look-ahead pre-check (--no-check)
            </label>
          </div>

          <Button
            size="md"
            onClick={handleStartBacktest}
            disabled={activeJobId !== null && progressPercent < 100 && !isCancelled && !jobError}
            className="gap-2 px-6"
          >
            <Play className="h-4 w-4 fill-current" />
            Run Backtest
          </Button>
        </div>
      </Card>

      {/* Progress / Status Area */}
      {activeJobId && (
        <ProgressBar
          percent={progressPercent}
          label={progressLabel}
          onCancel={handleCancel}
          isCancelled={isCancelled}
          isError={Boolean(jobError)}
          statusText="Simulating bars..."
        />
      )}

      {jobError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-4 text-xs text-destructive flex items-start gap-3">
          <AlertTriangle className="h-5 w-5 shrink-0" />
          <div>
            <p className="font-semibold">Backtest Execution Error</p>
            <p className="mt-1">{jobError}</p>
          </div>
        </div>
      )}

      {/* Results Section */}
      {result && (
        <div className="space-y-6 pt-2">
          {/* Header Bar with Check Status & Run ID */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card p-4">
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-1.5">
                <span className="text-xs font-semibold text-muted-foreground uppercase">Run ID:</span>
                <span className="font-mono text-sm font-bold text-foreground">
                  {result.run_id || "Unsaved"}
                </span>
              </div>
              <div className="flex items-center gap-1.5 border-l border-border pl-3">
                <span className="text-xs font-semibold text-muted-foreground uppercase">Checked:</span>
                {diagnostics?.checked ? (
                  <Badge variant="success" className="gap-1">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Passed Prefix & Lookback
                  </Badge>
                ) : (
                  <Badge variant="warning" className="gap-1">
                    <AlertTriangle className="h-3.5 w-3.5" /> Pre-check Skipped
                  </Badge>
                )}
              </div>
            </div>

            <div className="flex items-center gap-4 text-xs text-muted-foreground font-mono">
              <span>{result.currency}</span>
              <span>{result.period?.bars} bars</span>
              <span>{result.trades_count} trades</span>
            </div>
          </div>

          {/* Metric Cards Grid */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            <Card className="p-3">
              <p className="text-[11px] font-semibold text-muted-foreground uppercase">Total Return</p>
              <p
                className={`text-xl font-bold font-mono mt-1 ${
                  (metrics?.total_return ?? 0) >= 0 ? "text-emerald-500" : "text-destructive"
                }`}
              >
                {metrics?.total_return !== null && metrics?.total_return !== undefined
                  ? `${(metrics.total_return * 100).toFixed(2)}%`
                  : "-"}
              </p>
            </Card>

            <Card className="p-3">
              <p className="text-[11px] font-semibold text-muted-foreground uppercase">Sharpe Ratio</p>
              <p className="text-xl font-bold font-mono mt-1 text-primary">
                {metrics?.sharpe_ratio !== null && metrics?.sharpe_ratio !== undefined
                  ? metrics.sharpe_ratio.toFixed(2)
                  : "-"}
              </p>
            </Card>

            <Card className="p-3">
              <p className="text-[11px] font-semibold text-muted-foreground uppercase">Max Drawdown</p>
              <p className="text-xl font-bold font-mono mt-1 text-destructive">
                {metrics?.max_drawdown !== null && metrics?.max_drawdown !== undefined
                  ? `${(metrics.max_drawdown * 100).toFixed(2)}%`
                  : "-"}
              </p>
            </Card>

            <Card className="p-3">
              <p className="text-[11px] font-semibold text-muted-foreground uppercase">Win Rate</p>
              <p className="text-xl font-bold font-mono mt-1 text-foreground">
                {metrics?.win_rate !== null && metrics?.win_rate !== undefined
                  ? `${(metrics.win_rate * 100).toFixed(1)}%`
                  : "-"}
              </p>
            </Card>

            <Card className="p-3">
              <p className="text-[11px] font-semibold text-muted-foreground uppercase">Profit Factor</p>
              <p className="text-xl font-bold font-mono mt-1 text-foreground">
                {metrics?.profit_factor !== null && metrics?.profit_factor !== undefined
                  ? metrics.profit_factor.toFixed(2)
                  : "-"}
              </p>
            </Card>

            <Card className="p-3">
              <p className="text-[11px] font-semibold text-muted-foreground uppercase">Total Trades</p>
              <p className="text-xl font-bold font-mono mt-1 text-foreground">
                {metrics?.trades ?? 0}
              </p>
            </Card>
          </div>

          {/* Equity & Drawdown Charts */}
          <Card className="space-y-6">
            <EquityChart data={result.equity_curve as any} />
            <DrawdownChart data={result.equity_curve as any} />
          </Card>

          {/* Assumptions & Diagnostics Block */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Card>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-3 flex items-center gap-1.5">
                <Info className="h-4 w-4 text-primary" />
                Simulation Assumptions
              </h4>
              <ul className="divide-y divide-border text-xs font-mono text-muted-foreground">
                {result.assumptions?.map((line, idx) => (
                  <li key={idx} className="py-2">
                    {line}
                  </li>
                ))}
              </ul>
            </Card>

            <Card>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-3 flex items-center gap-1.5">
                <Layers className="h-4 w-4 text-primary" />
                Rule & Rejection Diagnostics
              </h4>
              <div className="space-y-3 text-xs">
                <div>
                  <span className="text-muted-foreground block mb-1">Rule Interventions:</span>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(diagnostics?.rule_counts || {}).map(([rule, cnt]) => (
                      <Badge key={rule} variant="secondary" className="font-mono">
                        {rule}: {cnt}
                      </Badge>
                    ))}
                    {Object.keys(diagnostics?.rule_counts || {}).length === 0 && (
                      <span className="text-muted-foreground italic">None triggered</span>
                    )}
                  </div>
                </div>

                <div className="pt-2 border-t border-border">
                  <span className="text-muted-foreground block mb-1">Order Rejections:</span>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(diagnostics?.rejection_counts || {}).map(([rej, cnt]) => (
                      <Badge key={rej} variant="danger" className="font-mono">
                        {rej}: {cnt}
                      </Badge>
                    ))}
                    {Object.keys(diagnostics?.rejection_counts || {}).length === 0 && (
                      <span className="text-muted-foreground italic">Zero rejections</span>
                    )}
                  </div>
                </div>
              </div>
            </Card>
          </div>

          {/* Trades Table (On-Demand Loading) */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  Trade Log ({result.trades_count} executions)
                </h4>
              </div>
              {!tradesExport && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={loadingTrades}
                  onClick={handleLoadTrades}
                  className="gap-1.5 text-xs"
                >
                  <Download className="h-3.5 w-3.5" />
                  {loadingTrades ? "Loading..." : "Load Trade Records"}
                </Button>
              )}
            </div>

            {tradesExport && (
              <TradesTable columns={tradesExport.columns} records={tradesExport.records} />
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
