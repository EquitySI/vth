"use client";

import React, { useState, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { Card, Button, Input, Badge } from "@/components/ui";
import { DatasetsTable } from "@/components/tables/DatasetsTable";
import { ProgressBar } from "@/components/progress/ProgressBar";
import {
  Database,
  DownloadCloud,
  X,
  AlertTriangle,
  RefreshCw,
  Plus,
} from "lucide-react";
import type { VtDataListV1 } from "@/lib/types.gen";

export default function DatasetsPage() {
  const { data, refetch } = useQuery<{ ok: boolean; data: VtDataListV1["data"] }>({
    queryKey: ["datasets"],
    queryFn: () => fetch("/api/datasets").then((r) => r.json()),
  });

  const datasets = data?.data?.items || [];

  // Download Form Modal State
  const [downloadModalOpen, setDownloadModalOpen] = useState<boolean>(false);
  const [downloadName, setDownloadName] = useState<string>("binance_btc_eth");
  const [downloadSymbols, setDownloadSymbols] = useState<string>("BTCUSDT, ETHUSDT");
  const [downloadInterval, setDownloadInterval] = useState<string>("1h");
  const [downloadFrom, setDownloadFrom] = useState<string>("2025-01-01T00:00:00Z");
  const [downloadTo, setDownloadTo] = useState<string>("2025-06-30T00:00:00Z");

  // Active Job State
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [jobPercent, setJobPercent] = useState<number>(0);
  const [jobLabel, setJobLabel] = useState<string>("");
  const [isCancelled, setIsCancelled] = useState<boolean>(false);
  const [jobError, setJobError] = useState<string | null>(null);
  const [refreshingName, setRefreshingName] = useState<string | null>(null);

  useEffect(() => {
    if (!activeJobId) return;

    const eventSource = new EventSource(`/api/jobs/${activeJobId}/events`);

    eventSource.onmessage = (e) => {
      try {
        const evt = JSON.parse(e.data);
        if (evt.event === "progress") {
          setJobPercent(evt.percent);
          if (evt.label) setJobLabel(evt.label);
        } else if (evt.event === "result") {
          setJobPercent(100);
          refetch();
          eventSource.close();
          setRefreshingName(null);
        } else if (evt.event === "cancelled") {
          setIsCancelled(true);
          eventSource.close();
          setRefreshingName(null);
        } else if (evt.event === "error") {
          setJobError(evt.error?.message || "Data operation failed");
          eventSource.close();
          setRefreshingName(null);
        }
      } catch {}
    };

    eventSource.onerror = () => {
      eventSource.close();
      setRefreshingName(null);
    };

    return () => {
      eventSource.close();
    };
  }, [activeJobId, refetch]);

  const handleStartDownload = async (e: React.FormEvent) => {
    e.preventDefault();
    setJobError(null);
    setIsCancelled(false);
    setJobPercent(0);
    setJobLabel("Preparing download...");

    const symbols = downloadSymbols
      .split(",")
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);

    const payload = {
      name: downloadName.trim().toLowerCase(),
      symbols,
      interval: downloadInterval,
      from: downloadFrom,
      to: downloadTo,
    };

    try {
      const res = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "data_fetch", request: payload }),
      });
      const json = await res.json();
      if (!json.ok) {
        setJobError(json.error?.message || "Failed to start download job");
      } else {
        setActiveJobId(json.data.id);
        setDownloadModalOpen(false);
      }
    } catch (err: any) {
      setJobError(err.message);
    }
  };

  const handleRefresh = async (name: string) => {
    setJobError(null);
    setIsCancelled(false);
    setJobPercent(0);
    setJobLabel(`Refreshing ${name}...`);
    setRefreshingName(name);

    try {
      const res = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "data_refresh", request: { name } }),
      });
      const json = await res.json();
      if (!json.ok) {
        setJobError(json.error?.message || "Failed to start refresh job");
        setRefreshingName(null);
      } else {
        setActiveJobId(json.data.id);
      }
    } catch (err: any) {
      setJobError(err.message);
      setRefreshingName(null);
    }
  };

  const handleCancelJob = async () => {
    if (!activeJobId) return;
    await fetch(`/api/jobs/${activeJobId}`, { method: "DELETE" });
    setIsCancelled(true);
    setRefreshingName(null);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            Parquet Datasets &amp; Ingestion
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Manage multi-market panel files, download Binance klines, and refresh cached snapshots.
          </p>
        </div>

        <Button
          onClick={() => setDownloadModalOpen(true)}
          className="gap-2 text-xs"
        >
          <DownloadCloud className="h-4 w-4" />
          Download New Data
        </Button>
      </div>

      {/* Progress Bar (Visible during download or refresh) */}
      {activeJobId && (
        <ProgressBar
          percent={jobPercent}
          label={jobLabel}
          onCancel={handleCancelJob}
          isCancelled={isCancelled}
          isError={Boolean(jobError)}
          statusText="Ingesting klines and symbol filters..."
        />
      )}

      {jobError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-4 text-xs text-destructive flex items-start gap-3">
          <AlertTriangle className="h-5 w-5 shrink-0" />
          <div>
            <p className="font-semibold">Dataset Operation Error</p>
            <p className="mt-1">{jobError}</p>
          </div>
        </div>
      )}

      {/* Datasets Table */}
      <DatasetsTable
        items={datasets}
        onRefresh={handleRefresh}
        refreshingName={refreshingName}
      />

      {/* Download New Data Modal */}
      {downloadModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs">
          <Card className="w-full max-w-lg space-y-4 bg-card border-border shadow-xl">
            <div className="flex items-center justify-between border-b border-border pb-3">
              <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
                <DownloadCloud className="h-4 w-4 text-primary" />
                Download New Binance Panel
              </h3>
              <button
                type="button"
                onClick={() => setDownloadModalOpen(false)}
                className="text-muted-foreground hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleStartDownload} className="space-y-4">
              <Input
                label="Dataset Name"
                placeholder="e.g. binance_top10_1h"
                value={downloadName}
                onChange={(e) => setDownloadName(e.target.value)}
                required
              />

              <Input
                label="Symbols (1 to 50 comma-separated)"
                placeholder="BTCUSDT, ETHUSDT, SOLUSDT"
                value={downloadSymbols}
                onChange={(e) => setDownloadSymbols(e.target.value)}
                required
              />

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1">
                    Interval
                  </label>
                  <select
                    value={downloadInterval}
                    onChange={(e) => setDownloadInterval(e.target.value)}
                    className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
                  >
                    <option value="1m">1m</option>
                    <option value="5m">5m</option>
                    <option value="15m">15m</option>
                    <option value="1h">1h</option>
                    <option value="4h">4h</option>
                    <option value="1d">1d</option>
                  </select>
                </div>

                <div className="col-span-2">
                  <Input
                    label="From Date (ISO UTC)"
                    value={downloadFrom}
                    onChange={(e) => setDownloadFrom(e.target.value)}
                    required
                  />
                </div>
              </div>

              <Input
                label="To Date (ISO UTC)"
                value={downloadTo}
                onChange={(e) => setDownloadTo(e.target.value)}
                required
              />

              <div className="flex items-center justify-end gap-3 pt-3 border-t border-border">
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => setDownloadModalOpen(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" className="gap-1.5">
                  <DownloadCloud className="h-4 w-4" /> Start Ingestion
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}
    </div>
  );
}
