"use client";

import React, { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Card, Button, Badge } from "@/components/ui";
import { PreviewTable } from "@/components/tables/PreviewTable";
import {
  ArrowLeft,
  Database,
  Calendar,
  Layers,
  FileSpreadsheet,
  Clock,
  Sparkles,
} from "lucide-react";
import type { VtDataShowV1, VtDataPreviewV1 } from "@/lib/types.gen";

export default function DatasetDetailPage() {
  const params = useParams();
  const router = useRouter();
  const name = params?.name as string;

  const [offset, setOffset] = useState<number>(0);
  const limit = 50;

  // Query metadata
  const { data: detailData, isLoading: loadingDetail } = useQuery<{
    ok: boolean;
    data: VtDataShowV1["data"];
  }>({
    queryKey: ["datasetDetail", name],
    queryFn: () => fetch(`/api/datasets/${name}`).then((r) => r.json()),
    enabled: Boolean(name),
  });

  // Query preview rows
  const { data: previewData, isLoading: loadingPreview } = useQuery<{
    ok: boolean;
    data: VtDataPreviewV1["data"];
  }>({
    queryKey: ["datasetPreview", name, offset],
    queryFn: () =>
      fetch(`/api/datasets/${name}/preview?limit=${limit}&offset=${offset}`).then((r) =>
        r.json()
      ),
    enabled: Boolean(name),
  });

  const dataset = detailData?.data;
  const preview = previewData?.data;

  if (loadingDetail) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
        Loading dataset metadata...
      </div>
    );
  }

  if (!dataset) {
    return (
      <div className="space-y-4">
        <Button variant="ghost" onClick={() => router.push("/datasets")} className="gap-2 text-xs">
          <ArrowLeft className="h-4 w-4" /> Back to Datasets
        </Button>
        <Card className="p-8 text-center text-muted-foreground">
          Dataset &apos;{name}&apos; not found.
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-border pb-4">
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            size="sm"
            onClick={() => router.push("/datasets")}
            className="h-8 px-2"
          >
            <ArrowLeft className="h-4 w-4" />
          </Button>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-bold font-mono text-foreground flex items-center gap-2">
                <Database className="h-5 w-5 text-rose-500" />
                {dataset.name}
              </h1>
              <Badge variant="secondary" className="capitalize">
                {dataset.source}
              </Badge>
              {dataset.refreshable && <Badge variant="success">Refreshable</Badge>}
            </div>
            <p className="text-xs text-muted-foreground mt-0.5">
              Path: {dataset.path} &bull; Updated:{" "}
              {dataset.updated_at ? new Date(dataset.updated_at).toLocaleString() : "-"}
            </p>
          </div>
        </div>
      </div>

      {/* Metadata Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card className="space-y-1">
          <span className="text-[11px] font-semibold text-muted-foreground uppercase flex items-center gap-1.5">
            <Layers className="h-3.5 w-3.5 text-primary" /> Symbols
          </span>
          <p className="text-xl font-bold font-mono text-foreground">{dataset.symbols}</p>
          <p className="text-[10px] text-muted-foreground truncate" title={dataset.symbol_list?.join(", ")}>
            {dataset.symbol_list?.slice(0, 5).join(", ")}
            {(dataset.symbol_list?.length || 0) > 5 ? "..." : ""}
          </p>
        </Card>

        <Card className="space-y-1">
          <span className="text-[11px] font-semibold text-muted-foreground uppercase flex items-center gap-1.5">
            <Clock className="h-3.5 w-3.5 text-emerald-500" /> Interval &amp; Rows
          </span>
          <p className="text-xl font-bold font-mono text-foreground">{dataset.interval}</p>
          <p className="text-[10px] text-muted-foreground">
            {dataset.rows.toLocaleString()} panel rows
          </p>
        </Card>

        <Card className="space-y-1">
          <span className="text-[11px] font-semibold text-muted-foreground uppercase flex items-center gap-1.5">
            <Calendar className="h-3.5 w-3.5 text-amber-500" /> Date Coverage
          </span>
          <p className="text-xs font-mono font-medium text-foreground">
            {new Date(dataset.start).toLocaleDateString()}
          </p>
          <p className="text-[10px] text-muted-foreground">
            to {new Date(dataset.end).toLocaleDateString()}
          </p>
        </Card>

        <Card className="space-y-1">
          <span className="text-[11px] font-semibold text-muted-foreground uppercase flex items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-cyan-500" /> Data Fingerprint
          </span>
          <p className="text-xs font-mono font-semibold text-foreground truncate" title={dataset.fingerprint}>
            {dataset.fingerprint.substring(0, 16)}...
          </p>
          <p className="text-[10px] text-muted-foreground">
            {(dataset.size_bytes / (1024 * 1024)).toFixed(2)} MB on disk
          </p>
        </Card>
      </div>

      {/* Schema Columns & Recipe Block */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Card className="space-y-3">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
            <FileSpreadsheet className="h-4 w-4 text-primary" />
            Parquet Columns Schema
          </h4>
          <div className="max-h-48 overflow-y-auto divide-y divide-border text-xs font-mono">
            {dataset.columns.map((col) => (
              <div key={col.name} className="py-1.5 flex items-center justify-between">
                <span className="font-semibold text-foreground">{col.name}</span>
                <span className="text-muted-foreground">{col.dtype}</span>
              </div>
            ))}
          </div>
        </Card>

        <Card className="space-y-3">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            Ingestion Recipe
          </h4>
          {dataset.recipe ? (
            <pre className="rounded-md border border-border bg-muted/40 p-3 font-mono text-[11px] text-foreground overflow-x-auto">
              {JSON.stringify(dataset.recipe, null, 2)}
            </pre>
          ) : (
            <p className="text-xs text-muted-foreground italic">
              No recipe recorded for this dataset (imported or synthetic panel).
            </p>
          )}
        </Card>
      </div>

      {/* Paged Preview Table */}
      <Card className="space-y-4">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          Panel Rows Preview
        </h4>
        <PreviewTable
          columns={preview?.columns || []}
          rows={preview?.rows || []}
          limit={limit}
          offset={offset}
          total={preview?.total || dataset.rows}
          onOffsetChange={setOffset}
        />
      </Card>
    </div>
  );
}
