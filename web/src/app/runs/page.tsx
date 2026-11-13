"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Card, Input, Button } from "@/components/ui";
import { RunsTable } from "@/components/tables/RunsTable";
import { Search, Filter, RotateCcw } from "lucide-react";
import type { VtRunsListV1 } from "@/lib/types.gen";

export default function RunsListPage() {
  const [page, setPage] = useState<number>(1);
  const pageSize = 15;
  const [alphaFilter, setAlphaFilter] = useState<string>("");
  const [profileFilter, setProfileFilter] = useState<string>("");
  const [kindFilter, setKindFilter] = useState<string>("");
  const [sinceFilter, setSinceFilter] = useState<string>("");

  const buildQuery = () => {
    const params = new URLSearchParams();
    params.set("page", String(page));
    params.set("pageSize", String(pageSize));
    if (alphaFilter.trim()) params.set("alpha", alphaFilter.trim());
    if (profileFilter.trim()) params.set("profile", profileFilter.trim());
    if (kindFilter.trim()) params.set("kind", kindFilter.trim());
    if (sinceFilter.trim()) params.set("since", sinceFilter.trim());
    return params.toString();
  };

  const { data, isLoading, refetch } = useQuery<{ ok: boolean; data: VtRunsListV1["data"] }>({
    queryKey: ["runs", page, alphaFilter, profileFilter, kindFilter, sinceFilter],
    queryFn: async () => {
      const res = await fetch(`/api/runs?${buildQuery()}`);
      return res.json();
    },
  });

  const handleResetFilters = () => {
    setAlphaFilter("");
    setProfileFilter("");
    setKindFilter("");
    setSinceFilter("");
    setPage(1);
  };

  const items = data?.data?.items || [];
  const total = data?.data?.total || 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            Stored Simulation Runs
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Browse, filter, and inspect immutable backtest and optimization snapshots.
          </p>
        </div>
      </div>

      {/* Filter Toolbar Card */}
      <Card className="p-4 space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <Input
            placeholder="Search by alpha name..."
            value={alphaFilter}
            onChange={(e) => {
              setAlphaFilter(e.target.value);
              setPage(1);
            }}
          />

          <div>
            <select
              value={kindFilter}
              onChange={(e) => {
                setKindFilter(e.target.value);
                setPage(1);
              }}
              className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="">All Run Kinds</option>
              <option value="backtest">Backtest</option>
              <option value="optimize">Optimize</option>
              <option value="compare">Compare</option>
            </select>
          </div>

          <div>
            <select
              value={profileFilter}
              onChange={(e) => {
                setProfileFilter(e.target.value);
                setPage(1);
              }}
              className="flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="">All Profiles</option>
              <option value="binance_spot">binance_spot</option>
              <option value="binance_spot_longshort">binance_spot_longshort</option>
            </select>
          </div>

          <div className="flex items-center gap-2">
            <Input
              type="date"
              placeholder="Since date"
              value={sinceFilter}
              onChange={(e) => {
                setSinceFilter(e.target.value);
                setPage(1);
              }}
            />
            {(alphaFilter || profileFilter || kindFilter || sinceFilter) && (
              <Button
                variant="ghost"
                size="sm"
                onClick={handleResetFilters}
                className="h-9 px-2 text-xs text-muted-foreground"
                title="Reset filters"
              >
                <RotateCcw className="h-4 w-4" />
              </Button>
            )}
          </div>
        </div>
      </Card>

      {/* Runs Table */}
      <RunsTable
        items={items}
        page={page}
        pageSize={pageSize}
        total={total}
        onPageChange={setPage}
      />
    </div>
  );
}
