"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Card, Button, Badge } from "@/components/ui";
import {
  Layers,
  CheckCircle2,
  AlertTriangle,
  FileCheck2,
  Shield,
  Coins,
  Scale,
  Calendar,
} from "lucide-react";
import type { VtProfilesListV1, VtProfilesShowV1 } from "@/lib/types.gen";

export default function ProfilesPage() {
  const { data: listData } = useQuery<{ ok: boolean; data: VtProfilesListV1["data"] }>({
    queryKey: ["profiles"],
    queryFn: () => fetch("/api/profiles").then((r) => r.json()),
  });

  const profiles = listData?.data?.items || [];

  // YAML Validator State
  const [yamlInput, setYamlInput] = useState<string>(`# Custom Market Profile
market_id: custom_binance
description: Custom research profile
currency: USDT
allow_short: true
max_leverage: 1.5
lot_size: 0.001
min_qty: 0.001
min_notional: 10.0
taker_fee_bps: 7.5
maker_fee_bps: 2.5
timezone: UTC
trading_days_per_year: 365
trading_sessions:
  - "00:00-24:00"
`);
  const [validating, setValidating] = useState<boolean>(false);
  const [validationResult, setValidationResult] = useState<{
    valid: boolean;
    problems: { field: string; message: string }[];
  } | null>(null);

  const handleValidateYaml = async () => {
    setValidating(true);
    setValidationResult(null);
    try {
      const res = await fetch("/api/profiles/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ yaml: yamlInput }),
      });
      const json = await res.json();
      if (json.ok) {
        setValidationResult({ valid: true, problems: [] });
      } else {
        setValidationResult({
          valid: false,
          problems: json.error?.details?.problems || [
            { field: "general", message: json.error?.message || "Validation failed" },
          ],
        });
      }
    } catch (err: any) {
      setValidationResult({
        valid: false,
        problems: [{ field: "network", message: err.message }],
      });
    } finally {
      setValidating(false);
    }
  };

  return (
    <div className="space-y-8">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            Market Profiles &amp; Validator
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Exchange trading session mechanics, fee schedules, lot sizes, and interactive YAML specification validator.
          </p>
        </div>
      </div>

      {/* Profile Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {/* Binance Spot Card */}
        <Card className="space-y-4">
          <div className="flex items-start justify-between">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-cyan-500/10 text-cyan-500">
                <Layers className="h-5 w-5" />
              </div>
              <div>
                <h3 className="font-mono font-bold text-base text-foreground">
                  binance_spot
                </h3>
                <p className="text-xs text-muted-foreground">Source: Built-in standard profile</p>
              </div>
            </div>
            <Badge variant="default">Quote: USDT</Badge>
          </div>

          <p className="text-xs text-muted-foreground leading-relaxed">
            Standard Binance spot trading rules with regular fee schedule and strict long-only execution.
          </p>

          {/* Plain English Rules List */}
          <div className="rounded-lg border border-border bg-card/40 p-3 space-y-2.5 text-xs">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
              Trading Rules in Plain Words
            </span>
            <ul className="space-y-1.5 text-muted-foreground">
              <li className="flex items-center gap-2">
                <Coins className="h-3.5 w-3.5 text-primary" />
                <span>Orders below <strong>5 USDT</strong> notional are automatically dropped.</span>
              </li>
              <li className="flex items-center gap-2">
                <Scale className="h-3.5 w-3.5 text-primary" />
                <span>Order lot size step is <strong>0.00001</strong> (minimum quantity 0.00001).</span>
              </li>
              <li className="flex items-center gap-2">
                <Shield className="h-3.5 w-3.5 text-primary" />
                <span>Shorting is <strong>disabled</strong> (long only, no borrowing or leverage &gt; 1.0).</span>
              </li>
              <li className="flex items-center gap-2">
                <Calendar className="h-3.5 w-3.5 text-primary" />
                <span>Taker fee: <strong>10 bps (0.10%)</strong>; 365 trading days/year (24/7 UTC).</span>
              </li>
            </ul>
          </div>
        </Card>

        {/* Binance Spot Long/Short Research Profile Card */}
        <Card className="space-y-4">
          <div className="flex items-start justify-between">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-purple-500/10 text-purple-500">
                <Layers className="h-5 w-5" />
              </div>
              <div>
                <h3 className="font-mono font-bold text-base text-foreground">
                  binance_spot_longshort
                </h3>
                <p className="text-xs text-muted-foreground">Source: profiles/binance_spot_longshort.yaml</p>
              </div>
            </div>
            <Badge variant="warning">Research Mode</Badge>
          </div>

          <p className="text-xs text-muted-foreground leading-relaxed">
            Hypothetical research profile extending Binance spot rules to allow simulated costless short positions.
          </p>

          {/* Plain English Rules List */}
          <div className="rounded-lg border border-border bg-card/40 p-3 space-y-2.5 text-xs">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
              Trading Rules in Plain Words
            </span>
            <ul className="space-y-1.5 text-muted-foreground">
              <li className="flex items-center gap-2">
                <Shield className="h-3.5 w-3.5 text-purple-400" />
                <span>Short positions are <strong>permitted</strong> (max leverage up to 2.0x).</span>
              </li>
              <li className="flex items-center gap-2">
                <Coins className="h-3.5 w-3.5 text-purple-400" />
                <span>Inherits 5 USDT minimum notional threshold from binance_spot.</span>
              </li>
              <li className="flex items-center gap-2">
                <Scale className="h-3.5 w-3.5 text-purple-400" />
                <span>Inherits 0.00001 lot size quantity step and 10 bps taker fee.</span>
              </li>
              <li className="flex items-center gap-2">
                <Calendar className="h-3.5 w-3.5 text-purple-400" />
                <span>Simulated short borrow fee is zero (results are optimistic).</span>
              </li>
            </ul>
          </div>
        </Card>
      </div>

      {/* Interactive Profile YAML Validator Panel */}
      <Card className="space-y-4">
        <div className="flex items-center justify-between border-b border-border pb-3">
          <div>
            <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
              <FileCheck2 className="h-4 w-4 text-primary" />
              Profile YAML Validator
            </h3>
            <p className="text-xs text-muted-foreground">
              Paste or draft a market profile YAML to validate against schema rules and parameter bounds.
            </p>
          </div>
          <Button
            size="sm"
            onClick={handleValidateYaml}
            disabled={validating}
            className="gap-1.5 text-xs"
          >
            {validating ? "Validating..." : "Validate Profile"}
          </Button>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div>
            <textarea
              value={yamlInput}
              onChange={(e) => setYamlInput(e.target.value)}
              rows={14}
              className="w-full rounded-md border border-input bg-card p-3 font-mono text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary shadow-sm"
              placeholder="Paste profile YAML here..."
            />
          </div>

          <div className="rounded-lg border border-border bg-card/40 p-4 space-y-3">
            <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground block">
              Validation Result
            </span>

            {!validationResult && (
              <p className="text-xs text-muted-foreground italic">
                Click &apos;Validate Profile&apos; to run schema checks against Spec 07 rules.
              </p>
            )}

            {validationResult?.valid && (
              <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-4 text-xs text-emerald-500 flex items-start gap-3">
                <CheckCircle2 className="h-5 w-5 shrink-0" />
                <div>
                  <p className="font-semibold">Profile is Valid</p>
                  <p className="mt-0.5 text-muted-foreground">
                    All required fields present, fee schedules and lot sizes adhere to Spec 07 contracts.
                  </p>
                </div>
              </div>
            )}

            {validationResult && !validationResult.valid && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-destructive">
                  <AlertTriangle className="h-4 w-4" />
                  <span>Validation Problems Found ({validationResult.problems.length})</span>
                </div>
                <div className="rounded-md border border-destructive/30 bg-destructive/5 divide-y divide-destructive/20 text-xs font-mono text-destructive">
                  {validationResult.problems.map((prob, idx) => (
                    <div key={idx} className="p-2.5 flex items-start justify-between">
                      <span className="font-bold underline">{prob.field}:</span>
                      <span>{prob.message}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </Card>
    </div>
  );
}
