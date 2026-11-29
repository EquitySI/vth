import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { errorText } from "../api/client";
import { type AnomaliesRequest, type AnomalyKind, datasetAnomalies, type SpreadAnomalies } from "../api/commands";
import { useI18n, type MessageKey } from "../lib/i18n";
import { Chart } from "./Chart";
import { fmt } from "./DataTable";

/** A threshold typed by the user: a finite number above zero, or null. */
export function parseThreshold(text: string): number | null {
  const value = Number(text.trim().replace(",", "."));
  return text.trim() !== "" && Number.isFinite(value) && value > 0 ? value : null;
}

const bps = (v: number | null | undefined) => (v == null ? "–" : v.toFixed(2));
const KIND_KEY: Record<AnomalyKind, MessageKey> = {
  spike: "compareHealth.kind.spike",
  wick: "compareHealth.kind.wick",
  zero_volume: "compareHealth.kind.zero_volume",
  flat: "compareHealth.kind.flat",
  spread_z: "compareHealth.kind.spread_z",
};

/** The "Compare & Health" tab: spread of symbol A against B and flagged bars of one dataset. */
export function CompareHealth({ id, symbols }: { id: string; symbols: string[] }) {
  const { t } = useI18n();
  const [a, setA] = useState(symbols[0] ?? "");
  const [b, setB] = useState(symbols[1] ?? "");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [pct, setPct] = useState("10");
  const [z, setZ] = useState("4");
  const [applied, setApplied] = useState<AnomaliesRequest | null>(null);
  const result = useQuery({
    queryKey: ["anomalies", id, applied],
    enabled: applied !== null,
    retry: false,
    queryFn: () => datasetAnomalies(id, applied as AnomaliesRequest),
  });

  if (symbols.length < 2) return <div className="card p-4 text-sm text-muted">{t("compareHealth.needTwo")}</div>;
  const thresholdPct = parseThreshold(pct);
  const zThreshold = parseThreshold(z);
  const problem = a === b ? t("compareHealth.sameSymbol") : thresholdPct === null || zThreshold === null ? t("compareHealth.badNumber") : "";
  const compare = () => {
    if (problem || thresholdPct === null || zThreshold === null) return;
    setApplied({ a, b, from: from || undefined, to: to || undefined, thresholdPct, zThreshold });
  };
  const pick = (label: string, value: string, set: (v: string) => void) => (
    <label className="text-sm">
      <span className="mb-0.5 block text-xs text-muted">{label}</span>
      <select className="input w-full sm:w-44" aria-label={label} value={value} onChange={(e) => set(e.target.value)}>
        {symbols.map((s) => <option key={s}>{s}</option>)}
      </select>
    </label>
  );
  const field = (label: string, value: string, set: (v: string) => void, type = "text") => (
    <label className="text-sm">
      <span className="mb-0.5 block text-xs text-muted">{label}</span>
      <input className="input w-full sm:w-40" aria-label={label} type={type} inputMode={type === "text" ? "decimal" : undefined} value={value} onChange={(e) => set(e.target.value)} />
    </label>
  );

  return (
    <div className="space-y-3">
      <div className="card space-y-3 p-3">
        <div className="grid grid-cols-1 gap-3 sm:flex sm:flex-wrap sm:items-end">
          {pick(t("compareHealth.symbolA"), a, setA)}
          {pick(t("compareHealth.symbolB"), b, setB)}
          {field(t("shared.from"), from, setFrom, "date")}
          {field(t("shared.to"), to, setTo, "date")}
          {field(t("compareHealth.thresholdPct"), pct, setPct)}
          {field(t("compareHealth.zThreshold"), z, setZ)}
          <button className="btn btn-primary" disabled={Boolean(problem) || result.isFetching} onClick={compare}>{t("compareHealth.compare")}</button>
        </div>
        {problem && <div className="text-sm text-warn">{problem}</div>}
      </div>
      {applied && result.isFetching && <div className="text-muted">{t("compareHealth.computing", { a: applied.a, b: applied.b })}</div>}
      {result.error && <pre className="whitespace-pre-wrap text-sm text-bad">{errorText(result.error)}</pre>}
      {result.data && !result.isFetching && <CompareResult out={result.data} />}
    </div>
  );
}

function CompareResult({ out }: { out: SpreadAnomalies }) {
  const { t } = useI18n();
  const { coverage, spread, volume, anomalies, series } = out;
  const tiles: [string, string][] = [
    [t("compareHealth.shared"), fmt(coverage.both)],
    [t("compareHealth.onlyIn", { symbol: out.a }), fmt(coverage.only_a)],
    [t("compareHealth.onlyIn", { symbol: out.b }), fmt(coverage.only_b)],
    [t("compareHealth.meanSpread"), bps(spread.mean)],
    [t("compareHealth.stdSpread"), bps(spread.std)],
    [t("compareHealth.medianSpread"), bps(spread.median)],
    [t("compareHealth.rangeSpread"), `${bps(spread.min)} → ${bps(spread.max)}`],
    [t("compareHealth.volumeShare", { symbol: out.a }), volume.share_a == null ? "–" : `${(volume.share_a * 100).toFixed(2)}%`],
  ];
  const lines = [
    { name: t("compareHealth.chartClose"), color: "#4c8dff", times: series.datetime, values: series.close },
    ...(series.step > 1
      ? [
          { name: t("compareHealth.chartLow"), color: "#8b95a7", width: 1 as const, times: series.datetime, values: series.low },
          { name: t("compareHealth.chartHigh"), color: "#8b95a7", width: 1 as const, times: series.datetime, values: series.high },
        ]
      : []),
  ];
  const health: [string, keyof SpreadAnomalies["health"]["a"]][] = [
    [t("compareHealth.colBars"), "bars"], [t("compareHealth.colDuplicates"), "duplicate_bars"],
    [t("compareHealth.colBadPrice"), "invalid_price_bars"], [t("compareHealth.colZeroVol"), "zero_volume_bars"],
    [t("compareHealth.colNullVol"), "null_volume_bars"], [t("compareHealth.colNegVol"), "negative_volume_bars"],
    [t("compareHealth.colFlat"), "flat_bars"],
  ];
  const excluded = spread.excluded.invalid_price + spread.excluded.non_finite;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {tiles.map(([label, value]) => (
          <div key={label} className="card px-3 py-2"><div className="text-xs text-muted">{label}</div><div className="text-lg font-semibold tabular-nums">{value}</div></div>
        ))}
      </div>
      <div className="card space-y-1 p-3 text-xs text-muted">
        <div>{t("compareHealth.formula", { n: excluded })}</div>
        <div>{t("compareHealth.volumeRule")}</div>
        {spread.reason && <div className="text-warn">{t("compareHealth.noShared", { reason: spread.reason })}</div>}
        {!spread.reason && spread.std_reason && <div className="text-warn">{t("compareHealth.notAvailable", { reason: spread.std_reason })}</div>}
        {volume.reason && <div className="text-warn">{t("compareHealth.notAvailable", { reason: volume.reason })}</div>}
      </div>
      {series.total > 0 && (
        <div className="card p-3">
          <div className="mb-1 text-sm font-medium">{t("compareHealth.chartTitle")}</div>
          <Chart lines={lines} height={260} />
          {series.step > 1 && <div className="mt-1 text-xs text-muted">{t("compareHealth.chartThinned", { points: series.datetime.length, total: series.total, step: series.step })}</div>}
        </div>
      )}
      <div className="card overflow-hidden">
        <div className="px-3 py-2 text-xs text-muted">{t("compareHealth.health")}</div>
        <div className="overflow-auto">
          <table className="grid" aria-label={t("compareHealth.health")}>
            <thead><tr><th>{t("compareHealth.colSymbol")}</th>{health.map(([label]) => <th key={label}>{label}</th>)}</tr></thead>
            <tbody>
              {([[out.a, out.health.a], [out.b, out.health.b]] as const).map(([symbol, row]) => (
                <tr key={symbol}><td className="font-medium">{symbol}</td>{health.map(([label, key]) => <td key={label} className="text-right tabular-nums">{fmt(row[key])}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="card overflow-hidden">
        <div className="space-y-1 px-3 py-2 text-sm">
          <div className="font-medium">{t("compareHealth.flagged", { total: anomalies.total })}</div>
          <div className="text-xs text-muted">{t("compareHealth.rules", { pct: out.thresholds.pct })}</div>
          <div className="text-xs text-warn">{t("compareHealth.lookAhead")}</div>
          {anomalies.truncated && <div className="text-xs text-muted">{t("compareHealth.flaggedShown", { shown: anomalies.items.length, total: anomalies.total })}</div>}
        </div>
        {anomalies.items.length === 0 ? (
          <div className="px-3 pb-3 text-sm text-good">{t("compareHealth.noFlags")}</div>
        ) : (
          <div className="max-h-96 overflow-auto">
            <table className="grid" aria-label={t("compareHealth.flagged", { total: anomalies.total })}>
              <thead><tr><th>{t("compareHealth.colTime")}</th><th>{t("compareHealth.colSymbol")}</th><th>{t("compareHealth.colFlag")}</th><th>{t("compareHealth.colValue")}</th><th>{t("compareHealth.colKnown")}</th></tr></thead>
              <tbody>
                {anomalies.items.map((r, i) => (
                  <tr key={`${r.datetime}-${r.symbol}-${r.kind}-${i}`}>
                    <td className="whitespace-nowrap">{r.datetime.replace("T", " ").replace("Z", "")}</td>
                    <td>{r.symbol ?? t("compareHealth.spreadSide")}</td>
                    <td>{t(KIND_KEY[r.kind])}</td>
                    <td className="text-right tabular-nums">{r.value == null ? "–" : r.value.toFixed(4)}</td>
                    <td className={r.known_at_bar ? "" : "text-warn"}>{r.known_at_bar ? t("compareHealth.yes") : t("compareHealth.noLookAhead")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <div className="text-xs text-muted">{t("compareHealth.caveat")}</div>
    </div>
  );
}
