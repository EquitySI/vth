"use client";

import React, { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Card, Button, Badge } from "@/components/ui";
import { StepsTable } from "@/components/tables/StepsTable";
import { EquityChart } from "@/components/charts/EquityChart";
import {
  ArrowLeft,
  Download,
  Trash2,
  CheckCircle2,
  AlertTriangle,
  FileCode,
  Clock,
  Layers,
  Database,
  Hash,
} from "lucide-react";
import type { VtRunsShowV1 } from "@/lib/types.gen";

export default function RunDetailPage() {
  const params = useParams();
  const router = useRouter();
  const id = params?.id as string;

  const [page, setPage] = useState<number>(1);
  const pageSize = 20;
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState<boolean>(false);
  const [deleting, setDeleting] = useState<boolean>(false);
  const [exportNotice, setExportNotice] = useState<string | null>(null);

  const { data, isLoading, refetch } = useQuery<{ ok: boolean; data: VtRunsShowV1["data"] }>({
    queryKey: ["runDetail", id, page],
    queryFn: async () => {
      const res = await fetch(`/api/runs/${id}?page=${page}&pageSize=${pageSize}&withCurve=true`);
      return res.json();
    },
    enabled: Boolean(id),
  });

  const run = data?.data?.run;
  const steps = data?.data?.steps || [];
  const total = data?.data?.total || 0;
  const equityCurve = data?.data?.equity_curve || null;

  const handleDelete = async () => {
    setDeleting(true);
    try {
      const res = await fetch(`/api/runs/${id}`, { method: "DELETE" });
      const json = await res.json();
      if (json.ok) {
        router.push("/runs");
      }
    } finally {
      setDeleting(false);
      setDeleteConfirmOpen(false);
    }
  };

  const handleExport = async (what: string, format: string) => {
    try {
      const url = `/api/runs/${id}/export?what=${what}&format=${format}`;
      const res = await fetch(url);
      const json = await res.json();
      if (json.ok) {
        const blob = new Blob([JSON.stringify(json.data, null, 2)], { type: "application/json" });
        const downloadUrl = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = downloadUrl;
        a.download = `${run?.alpha}_${what}_${id.substring(0, 8)}.${format}`;
        a.click();
        URL.revokeObjectURL(downloadUrl);
        setExportNotice(`Exported ${what} as ${format}`);
        setTimeout(() => setExportNotice(null), 3000);
      }
    } catch (err: any) {
      alert(`Export failed: ${err.message}`);
    }
  };

  if (isLoading) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
        Loading run metadata from snapshot store...
      </div>
    );
  }

  if (!run) {
    return (
      <div className="space-y-4">
        <Button variant="ghost" onClick={() => router.push("/runs")} className="gap-2 text-xs">
          <ArrowLeft className="h-4 w-4" /> Back to Runs
        </Button>
        <Card className="p-8 text-center text-muted-foreground">
          Run &apos;{id}&apos; not found in alpha.sqlite3 database.
        </Card>
      </div>
    );
  }

  const kindBadge =
    run.kind === "backtest" ? "default" : run.kind === "optimize" ? "success" : "warning";

  return (
    <div className="space-y-6">
      {/* Top Header & Actions */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-border pb-4">
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            size="sm"
            onClick={() => router.push("/runs")}
            className="h-8 px-2"
          >
            <ArrowLeft className="h-4 w-4" />
          </Button>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-bold font-mono text-foreground">
                Run {run.id.substring(0, 8)}
              </h1>
              <Badge variant={kindBadge} className="capitalize">
                {run.kind}
              </Badge>
              {run.checked ? (
                <Badge variant="success" className="gap-1">
                  <CheckCircle2 className="h-3.5 w-3.5" /> Checked
                </Badge>
              ) : (
                <Badge variant="warning" className="gap-1">
                  <AlertTriangle className="h-3.5 w-3.5" /> Unchecked
                </Badge>
              )}
            </div>
            <p className="text-xs text-muted-foreground mt-0.5">
              Created on {new Date(run.created_at).toLocaleString()}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Export Dropdown / Buttons */}
          <Button
            variant="outline"
            size="sm"
            onClick={() => handleExport("result", "json")}
            className="h-8 gap-1.5 text-xs"
          >
            <Download className="h-3.5 w-3.5" /> Export Result
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => handleExport("equity", "json")}
            className="h-8 gap-1.5 text-xs"
          >
            <Download className="h-3.5 w-3.5" /> Export Equity
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => handleExport("trades", "json")}
            className="h-8 gap-1.5 text-xs"
          >
            <Download className="h-3.5 w-3.5" /> Export Trades
          </Button>

          {/* Delete Button */}
          <Button
            variant="danger"
            size="sm"
            onClick={() => setDeleteConfirmOpen(true)}
            className="h-8 gap-1.5 text-xs"
          >
            <Trash2 className="h-3.5 w-3.5" /> Delete
          </Button>
        </div>
      </div>

      {exportNotice && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-500">
          {exportNotice}
        </div>
      )}

      {/* Delete Confirmation Modal / Alert */}
      {deleteConfirmOpen && (
        <div className="rounded-xl border border-destructive/50 bg-destructive/10 p-4 space-y-3">
          <p className="text-sm font-semibold text-destructive">
            Are you sure you want to permanently delete run {run.id}?
          </p>
          <p className="text-xs text-muted-foreground">
            This will cascade delete all parameter steps and recorded artifacts (equity, trades, positions) from alpha.sqlite3.
          </p>
          <div className="flex items-center gap-3">
            <Button
              variant="danger"
              size="sm"
              disabled={deleting}
              onClick={handleDelete}
            >
              {deleting ? "Deleting..." : "Yes, Delete Run"}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setDeleteConfirmOpen(false)}
            >
              Cancel
            </Button>
          </div>
        </div>
      )}

      {/* Run Metadata Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card className="space-y-1">
          <span className="text-[11px] font-semibold text-muted-foreground uppercase flex items-center gap-1.5">
            <FileCode className="h-3.5 w-3.5 text-primary" /> Alpha Strategy
          </span>
          <p className="text-base font-semibold text-foreground font-mono">{run.alpha}</p>
          <p className="text-[10px] text-muted-foreground truncate" title={run.alpha_source_sha}>
            SHA: {run.alpha_source_sha ? run.alpha_source_sha.substring(0, 16) : "N/A"}
          </p>
        </Card>

        <Card className="space-y-1">
          <span className="text-[11px] font-semibold text-muted-foreground uppercase flex items-center gap-1.5">
            <Layers className="h-3.5 w-3.5 text-cyan-500" /> Market Profile
          </span>
          <p className="text-base font-semibold text-foreground font-mono">{run.profile}</p>
          <p className="text-[10px] text-muted-foreground">
            {run.combinations} combination{run.combinations > 1 ? "s" : ""}
          </p>
        </Card>

        <Card className="space-y-1">
          <span className="text-[11px] font-semibold text-muted-foreground uppercase flex items-center gap-1.5">
            <Database className="h-3.5 w-3.5 text-rose-500" /> Dataset Panel
          </span>
          <p className="text-base font-semibold text-foreground font-mono truncate" title={run.data_path || ""}>
            {run.data_path ? run.data_path.split("/").pop() : "N/A"}
          </p>
          <p className="text-[10px] text-muted-foreground">
            {run.symbols} symbols &bull; {run.bar_interval} interval
          </p>
        </Card>

        <Card className="space-y-1">
          <span className="text-[11px] font-semibold text-muted-foreground uppercase flex items-center gap-1.5">
            <Clock className="h-3.5 w-3.5 text-emerald-500" /> Engine & Duration
          </span>
          <p className="text-base font-semibold text-foreground font-mono">
            {run.seconds ? `${run.seconds.toFixed(2)}s` : "-"}
          </p>
          <p className="text-[10px] text-muted-foreground">
            v{run.engine_version} &bull; FP: {run.data_fingerprint ? run.data_fingerprint.substring(0, 12) : "-"}
          </p>
        </Card>
      </div>

      {/* Note Block when present */}
      {run.note && (
        <Card className="bg-muted/30 border-muted">
          <span className="text-xs font-semibold text-muted-foreground uppercase block mb-1">
            Run Note:
          </span>
          <p className="text-xs font-mono text-foreground">{run.note}</p>
        </Card>
      )}

      {/* Equity Curve when stored */}
      {equityCurve && equityCurve.length > 0 && (
        <Card className="space-y-4">
          <h3 className="text-sm font-semibold text-foreground">Equity Curve Snapshot</h3>
          <EquityChart data={equityCurve as any} />
        </Card>
      )}

      {/* Ranked Steps Table */}
      <Card className="space-y-4">
        <h3 className="text-sm font-semibold text-foreground">
          Step Ranking &amp; Artifact Details ({total} total steps)
        </h3>
        <StepsTable steps={steps} inSampleOnly={!run.split_at} />
      </Card>
    </div>
  );
}
