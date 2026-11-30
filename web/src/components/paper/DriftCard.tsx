import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import { errorText } from "../../api/client";
import { type LiveDrift, liveDrift } from "../../api/commands";
import { listAccounts } from "../../api/connectors";
import { useI18n } from "../../lib/i18n";

/** `null` is "unknown", never zero: a metric the stored records cannot give. */
export const bps = (v: number | null | undefined): string => (v === null || v === undefined ? "–" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}`);
const ms = (v: number | null | undefined): string => (v === null || v === undefined ? "–" : `${v} ms`);

/** A number the report gave; `null`, a missing key (an older server) or NaN is not one. */
const known = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
export const bpsUnit = (v: number, signed = true): string => `${signed && v >= 0 ? "+" : ""}${v.toFixed(2)} bps`;
/** `fill_rate` is 0..1; a real 0 shows as 0.0%. */
export const rate = (v: number): string => `${(v * 100).toFixed(1)}%`;
/** An ISO time in the viewer's local time; text that is not a time is shown as received. */
export const localTime = (iso: string): string => {
  const at = Date.parse(iso);
  return Number.isNaN(at) ? iso : new Date(at).toLocaleString();
};

type FillKey = "implementation_shortfall_bps" | "fill_rate" | "fee_delta" | "tracking_error_bps";
const METRICS: readonly [FillKey, "shortfall" | "fillRate" | "feeDelta" | "tracking", (v: number) => string][] = [
  ["implementation_shortfall_bps", "shortfall", (v) => bpsUnit(v)],
  ["fill_rate", "fillRate", rate],
  ["fee_delta", "feeDelta", (v) => bpsUnit(v)],
  ["tracking_error_bps", "tracking", (v) => bpsUnit(v, false)],
];
const FILL_STATES = ["read", "stale", "unknown"] as const;

/** Read-only drift of one live account (`vth live drift`): the decision close against the venue
 *  quote at submit, and the fill metrics from the fills already stored. A `null` metric is
 *  unknown with the report's reason, never zero. The `next` command is text only: nothing runs it. */
export function DriftCard() {
  const { t } = useI18n();
  const accounts = useQuery({ queryKey: ["connector-accounts"], queryFn: listAccounts, retry: false });
  const [picked, setPicked] = useState("");
  const [threshold, setThreshold] = useState(25);
  const account = picked || accounts.data?.[0]?.key || "";
  const drift = useQuery<LiveDrift>({
    queryKey: ["live-drift", account, threshold],
    queryFn: () => liveDrift(account, threshold),
    enabled: !!account && Number.isFinite(threshold) && threshold >= 0,
    retry: false,
  });
  const d = drift.data;
  const slip = d?.summary.arrival_slippage_bps;
  const fills = d?.fills;
  const fillState = FILL_STATES.find((s) => s === fills?.state) ?? "unknown";
  const unknown = (reason: string | null | undefined): string =>
    !reason ? t("drift.state.unknown") : reason.startsWith("unknown") ? reason : t("drift.unknownWhy", { reason });
  const symbolValue = (v: number | null | undefined, show: (v: number) => string) =>
    known(v) ? show(v) : <span className="text-muted" title={fills?.reason ?? undefined}>{t("drift.state.unknown")}</span>;
  return (
    <section className="card space-y-3 p-4" aria-label={t("drift.title")}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="mr-auto">
          <div className="text-xs font-medium uppercase text-muted">{t("drift.title")}</div>
          <div className="text-xs text-muted">{t("drift.sub")}</div>
        </div>
        <select className="input w-auto" aria-label={t("drift.account")} value={account} onChange={(e) => setPicked(e.target.value)}>
          {(accounts.data ?? []).map((a) => <option key={a.key} value={a.key}>{a.key}</option>)}
        </select>
        <label className="text-xs text-muted">{t("drift.threshold")}
          <input className="input ml-1 w-20" type="number" min={0} step={1} aria-label={t("drift.threshold")} value={threshold}
            onChange={(e) => setThreshold(Number(e.target.value))} />
        </label>
      </div>
      {accounts.isSuccess && accounts.data.length === 0 && <div className="text-sm text-muted">{t("drift.noAccount")}</div>}
      {drift.isError && <div className="text-sm text-bad" role="alert">{errorText(drift.error)}</div>}
      {d && (
        <>
          {d.alert.state === "alert" && (
            <div className="flex items-center gap-2 rounded border border-bad p-2 text-sm text-bad" role="alert">
              <AlertTriangle size={14} /> {t("drift.alert", { symbols: d.alert.symbols.join(", "), threshold: d.threshold_bps })}
            </div>
          )}
          <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
            <div className="stat"><div className="k">{t("drift.state")}</div><div className="v">{t(`drift.state.${d.alert.state}`)}</div></div>
            <div className="stat"><div className="k">{t("drift.weighted")}</div><div className="v">{bps(slip?.weighted_bps)}</div></div>
            <div className="stat"><div className="k">{t("drift.worst")}</div><div className="v">{bps(slip?.worst_bps)}</div></div>
            <div className="stat"><div className="k">{t("drift.latency")}</div><div className="v">{ms(d.summary.latency.median_ms)} / {ms(d.summary.latency.p95_ms)}</div></div>
            <div className="stat"><div className="k">{t("drift.orders")}</div><div className="v">{t("drift.ordersValue", { measured: slip?.measured ?? 0, sent: d.summary.sent, submits: d.outcomes.submits })}</div></div>
          </div>
          <div className="space-y-2 text-xs" aria-label={t("drift.fills")}>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-muted">{t("drift.fillState")}</span>
              <span className={`badge ${fillState === "read" ? "up" : fillState === "stale" ? "warn" : ""}`} data-testid="drift-fill-state">
                {t(`drift.fillState.${fillState}`)}
              </span>
              {fills?.reason && <span className="text-muted">{fills.reason}</span>}
            </div>
            {fills && "read_through" in fills && (
              <div><span className="text-muted">{t("drift.readThrough")}: </span>
                <span data-testid="drift-read-through">{fills.read_through ? localTime(fills.read_through) : t("drift.state.unknown")}</span>
              </div>
            )}
            {fillState !== "read" && fills?.next && (
              <div><span className="text-muted">{t("drift.next")}: </span><code className="select-all break-all" data-testid="drift-next">{fills.next}</code></div>
            )}
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1 md:grid-cols-4">
              {METRICS.map(([key, label, show]) => {
                const v = fills?.[key];
                return (
                  <div key={key}><dt className="text-muted">{t(`drift.${label}`)}</dt>
                    <dd data-testid={`drift-${key}`}>{known(v) ? show(v) : unknown(fills?.reasons?.[key] ?? fills?.reason)}</dd>
                  </div>
                );
              })}
            </dl>
          </div>
          <table className="table text-xs">
            <thead><tr><th>{t("drift.colSymbol")}</th><th>{t("drift.colOrders")}</th><th>{t("drift.colMeasured")}</th><th>{t("drift.weighted")}</th><th>{t("drift.worst")}</th><th>{t("drift.colShortfall")}</th><th>{t("drift.fillRate")}</th><th>{t("drift.state")}</th></tr></thead>
            <tbody>
              {d.symbols.map((s) => (
                <tr key={s.symbol}>
                  <td>{s.symbol}</td><td>{s.orders}</td><td>{s.measured}</td><td>{bps(s.weighted_bps)}</td><td>{bps(s.worst_bps)}</td>
                  <td>{symbolValue(s.shortfall_bps, (v) => bpsUnit(v))}</td><td>{symbolValue(s.fill_rate, rate)}</td>
                  <td className={s.alert ? "text-bad" : ""}>{t(s.alert === null ? "drift.state.unknown" : s.alert ? "drift.state.alert" : "drift.state.ok")}</td>
                </tr>
              ))}
              {d.symbols.length === 0 && <tr><td colSpan={8} className="text-muted">{t("drift.noOrders")}</td></tr>}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
