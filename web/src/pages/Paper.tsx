import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Play, Square } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { errorText } from "../api/client";
import { paperControl, paperTable, startPaper } from "../api/commands";
import { useAlphas, useDatasets, usePaperStatus, useProfiles } from "../api/hooks";
import { cancelJob, useJobs } from "../api/jobs";
import { Chart } from "../components/Chart";
import { Page } from "../components/Layout";
import { DriftCard } from "../components/paper/DriftCard";
import { markup } from "../components/RichText";
import { useI18n } from "../lib/i18n";
import { type RiskForm, RiskPanel, riskBody } from "../components/RiskPanel";

const fmt = (v: number | null | undefined, digits = 2) =>
  v === null || v === undefined ? "–" : v.toLocaleString(undefined, { maximumFractionDigits: digits });

/** Paper trading: the same alpha on closed bars against the simulated account (Spec 15).
 *  The session itself is a `vth paper start` job; this page only starts it and reads its state. */
export function Paper() {
  const { t } = useI18n();
  const qc = useQueryClient();
  const status = usePaperStatus();
  const alphas = useAlphas();
  const datasets = useDatasets();
  const profiles = useProfiles();
  const jobs = useJobs();
  const [alpha, setAlpha] = useState("");
  const [dataset, setDataset] = useState("");
  const [profile, setProfile] = useState("binance_spot");
  const [maxOrder, setMaxOrder] = useState("2000");
  const [follow, setFollow] = useState(false);
  const [fresh, setFresh] = useState(false);
  const [risk, setRisk] = useState<RiskForm>({});
  const [error, setError] = useState("");

  // The address names the session this page shows, so the dock can send it as context.
  const [query, setQuery] = useSearchParams();
  const sessionId = status.data?.session?.id;
  useEffect(() => {
    if (sessionId && query.get("session") !== sessionId) {
      const next = new URLSearchParams(query);
      next.set("session", sessionId);
      setQuery(next, { replace: true });
    }
  }, [sessionId, query, setQuery]);

  const running = jobs.find((j) => j.kind === "paper" && (j.state === "running" || j.state === "queued"));
  const data = status.data;
  const equity = useQuery({
    queryKey: ["paper-equity", data?.last_bar],
    enabled: !!data?.session,
    queryFn: () => paperTable("equity", 1000),
  });
  const fills = useQuery({
    queryKey: ["paper-fills", data?.counts.fills],
    enabled: !!data?.session,
    queryFn: () => paperTable("fills", 15),
  });
  const lines = useMemo(() => {
    const c = equity.data?.columns;
    return c ? [{ name: t("paper.equity"), color: "#4c8dff", area: true, times: c.datetime as string[], values: c.equity as number[] }] : [];
  }, [equity.data, t]);

  const act = async (action: "pause" | "resume" | "stop", flatten = false) => {
    try {
      setError("");
      await paperControl(action, flatten);
      await qc.invalidateQueries({ queryKey: ["paper-status"] });
    } catch (e) {
      setError(errorText(e));
    }
  };

  const start = () => {
    setError("");
    const chosenAlpha = alpha || alphas.data?.[0]?.name || "";
    const chosenData = dataset || datasets.data?.[0]?.id || "";
    if (!chosenAlpha || !chosenData) return setError(t("paper.pickFirst"));
    startPaper(
      { alpha: chosenAlpha, dataset: chosenData, profile, maxOrderValue: Number(maxOrder), follow, newSession: fresh, risk: riskBody(risk) },
      (job) => {
        if (job.state === "failed") setError(job.error?.message ?? t("paper.sessionFailed"));
        void qc.invalidateQueries({ queryKey: ["paper-status"] });
      },
    );
  };

  const fillRows = (() => {
    const c = fills.data?.columns;
    if (!c) return [];
    const n = (c.fill_id ?? []).length;
    return Array.from({ length: n }, (_, i) => Object.fromEntries(Object.entries(c).map(([k, v]) => [k, v[i]])));
  })();

  return (
    <Page title={t("paper.title")} sub={t("paper.sub")}>
      <div className="grid gap-4 xl:grid-cols-[22rem_1fr]">
        <div className="space-y-4">
          <div className="card space-y-2 p-4">
            <div className="text-xs font-medium uppercase text-muted">{t("paper.startSession")}</div>
            <select className="input" aria-label={t("paper.alpha")} value={alpha} onChange={(e) => setAlpha(e.target.value)}>
              {(alphas.data ?? []).map((a) => <option key={a.name}>{a.name}</option>)}
            </select>
            <select className="input" aria-label={t("paper.dataset")} value={dataset} onChange={(e) => setDataset(e.target.value)}>
              {(datasets.data ?? []).map((d) => <option key={d.id}>{d.id}</option>)}
            </select>
            <select className="input" aria-label={t("paper.profile")} value={profile} onChange={(e) => setProfile(e.target.value)}>
              {(profiles.data ?? []).filter((p) => p.valid).map((p) => <option key={p.id}>{p.id}</option>)}
            </select>
            <label className="block text-xs text-muted">{t("paper.maxOrder")}
              <input className="input mt-1" inputMode="decimal" value={maxOrder} onChange={(e) => setMaxOrder(e.target.value.replace(/[^0-9.]/g, ""))} />
            </label>
            <label className="flex items-center gap-2 text-xs text-muted">
              <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} />
              {markup(t("paper.follow"))}
            </label>
            <label className="flex items-center gap-2 text-xs text-muted">
              <input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} /> {t("paper.fresh")}
            </label>
            <RiskPanel value={risk} onChange={setRisk} />
            <div className="flex gap-2">
              <button className="btn btn-primary flex-1 justify-center" onClick={start} disabled={!!running}><Play size={14} /> {t("paper.start")}</button>
              {running && <button className="btn" onClick={() => cancelJob(running.id)}>{t("paper.stopProcess")}</button>}
            </div>
            {running && <div className="text-xs text-good">{t("paper.running", { n: running.progress.toFixed(0) })}</div>}
            {error && <pre className="whitespace-pre-wrap text-xs text-bad">{error}</pre>}
          </div>
        </div>

        <div className="space-y-4">
          {!data?.session ? (
            <div className="card p-4 text-muted">{markup(t("paper.noSession"))}</div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-5">
                <div className="stat"><div className="k">{t("paper.state")}</div><div className="v">{data.control_state}</div></div>
                <div className="stat"><div className="k">{t("paper.equity")}</div><div className="v">{fmt(data.equity)}</div></div>
                <div className="stat"><div className="k">{t("paper.cash")}</div><div className="v">{fmt(data.cash)}</div></div>
                <div className="stat"><div className="k">{t("paper.drawdown")}</div><div className="v">{data.drawdown === null ? "–" : `${(data.drawdown * 100).toFixed(2)}%`}</div></div>
                <div className="stat"><div className="k">{t("paper.fills")}</div><div className="v">{data.counts.fills}</div></div>
              </div>
              <div className="card p-4">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-sm text-muted">{data.session.alpha} · {data.session.feed} · {t("paper.lastBar", { bar: data.last_bar ?? "–" })}</span>
                  <span className="flex gap-2">
                    <button className="btn" onClick={() => void act("pause")}><Pause size={14} /> {t("paper.pause")}</button>
                    <button className="btn" onClick={() => void act("resume")}><Play size={14} /> {t("paper.resume")}</button>
                    <button className="btn" onClick={() => void act("stop")}><Square size={14} /> {t("paper.stop")}</button>
                    <button className="btn" title={t("paper.flattenTitle")} onClick={() => void act("stop", true)}>{t("paper.flatten")}</button>
                  </span>
                </div>
                <Chart lines={lines} height={220} />
              </div>
              <div className="grid gap-4 lg:grid-cols-2">
                <div className="card overflow-x-auto">
                  <table className="grid">
                    <thead><tr><th>{t("paper.colSymbol")}</th><th>{t("paper.colQty")}</th><th>{t("paper.colAvgPrice")}</th><th>{t("paper.colValue")}</th></tr></thead>
                    <tbody>
                      {data.positions.map((p) => <tr key={p.symbol}><td>{p.symbol}</td><td>{fmt(p.qty, 6)}</td><td>{fmt(p.avg_price, 4)}</td><td>{fmt(p.market_value)}</td></tr>)}
                      {data.positions.length === 0 && <tr><td colSpan={4} className="text-muted">{t("paper.flat")}</td></tr>}
                    </tbody>
                  </table>
                </div>
                <div className="card overflow-x-auto">
                  <table className="grid">
                    <thead><tr><th>{t("paper.colTime")}</th><th>{t("paper.colSymbol")}</th><th>{t("paper.colSide")}</th><th>{t("paper.colQty")}</th><th>{t("paper.colPrice")}</th></tr></thead>
                    <tbody>
                      {fillRows.map((f, i) => <tr key={i}><td>{String(f.datetime)}</td><td>{String(f.symbol)}</td><td>{String(f.side)}</td><td>{fmt(f.qty as number, 6)}</td><td>{fmt(f.price as number, 4)}</td></tr>)}
                    </tbody>
                  </table>
                </div>
              </div>
              <div className="card p-3 text-xs">
                <div className="mb-1 font-medium uppercase text-muted">{t("paper.recentEvents")}</div>
                {data.events.length === 0 && <div className="text-muted">{t("paper.none")}</div>}
                {data.events.map((e, i) => <div key={i}><span className="text-muted">{e.at}</span> {e.code}</div>)}
              </div>
            </>
          )}
          <DriftCard />
        </div>
      </div>
    </Page>
  );
}
