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

/** Read-only drift of one live account (`vth live drift`): the decision close against the venue
 *  quote at submit. Venue fills are not stored, so fill-based metrics always read as unknown. */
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
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs md:grid-cols-4" aria-label={t("drift.fills")}>
            {(["shortfall", "fillRate", "feeDelta", "tracking"] as const).map((k) => (
              <div key={k}><dt className="text-muted">{t(`drift.${k}`)}</dt><dd>{t("drift.unknownFills")}</dd></div>
            ))}
          </dl>
          <table className="table text-xs">
            <thead><tr><th>{t("drift.colSymbol")}</th><th>{t("drift.colOrders")}</th><th>{t("drift.colMeasured")}</th><th>{t("drift.weighted")}</th><th>{t("drift.worst")}</th><th>{t("drift.state")}</th></tr></thead>
            <tbody>
              {d.symbols.map((s) => (
                <tr key={s.symbol}>
                  <td>{s.symbol}</td><td>{s.orders}</td><td>{s.measured}</td><td>{bps(s.weighted_bps)}</td><td>{bps(s.worst_bps)}</td>
                  <td className={s.alert ? "text-bad" : ""}>{t(s.alert === null ? "drift.state.unknown" : s.alert ? "drift.state.alert" : "drift.state.ok")}</td>
                </tr>
              ))}
              {d.symbols.length === 0 && <tr><td colSpan={6} className="text-muted">{t("drift.noOrders")}</td></tr>}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
