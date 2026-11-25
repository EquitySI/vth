import { Link } from "react-router-dom";
import { useDatasets, useLibrary, useOhlcvCatalog, useRuns } from "../api/hooks";
import { useJobs } from "../api/jobs";
import { Page } from "../components/Layout";
import { Badge, Stat } from "../components/ui";
import { ago, metric, metricTone, num } from "../lib/format";
import { useI18n } from "../lib/i18n";

export function Overview() {
  const { t } = useI18n();
  const runs = useRuns({ page: 1, page_size: 8 });
  const lib = useLibrary();
  const datasets = useDatasets();
  const catalog = useOhlcvCatalog();
  const jobs = useJobs();
  const rows = lib.data ?? [];
  const top = rows.filter((r) => r.metrics?.sharpe_ratio != null).sort((a, b) => (b.metrics!.sharpe_ratio ?? 0) - (a.metrics!.sharpe_ratio ?? 0)).slice(0, 6);
  const live = jobs.filter((j) => j.kind === "live" && j.state === "running").length;
  return (
    <Page title={t("overview.title")} sub={t("overview.sub")}>
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-6">
        <Link to="/alphas"><Stat label={t("overview.statAlphas")}>{rows.length}</Stat></Link>
        <Link to="/alphas?runs=with"><Stat label={t("overview.statWithBacktest")}>{rows.filter((r) => r.succeeded > 0).length}</Stat></Link>
        <Link to="/runs"><Stat label={t("overview.statRuns")}>{runs.data?.total ?? 0}</Stat></Link>
        <Link to="/datasets"><Stat label={t("overview.statDatasets")}>{datasets.data?.length ?? 0}</Stat></Link>
        <Link to="/ohlcv"><Stat label={t("overview.statBars")}>{(catalog.data?.rows ?? 0).toLocaleString()}</Stat></Link>
        <Link to="/datasets"><Stat label={t("overview.statLiveFeeds")} tone={live ? "up" : ""}>{live}</Stat></Link>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <section className="card overflow-x-auto">
          <div className="flex items-center justify-between px-4 pt-3"><h3 className="font-semibold">{t("overview.bestBySharpe")}</h3><Link className="text-accent" to="/alphas">{t("overview.allAlphas")}</Link></div>
          <table className="grid">
            <thead><tr><th>{t("overview.colAlpha")}</th><th className="r">{t("overview.colSharpe")}</th><th className="r">{t("overview.colReturn")}</th><th className="r">{t("overview.colMaxDd")}</th></tr></thead>
            <tbody>
              {top.map((r) => (
                <tr key={r.name}>
                  <td><Link className="font-medium text-accent" to={`/alphas?open=${r.name}`}>{r.name}</Link><div className="text-xs text-faint">{r.last_run?.dataset} · {r.last_run?.profile}</div></td>
                  <td className={`num r ${metricTone("sharpe_ratio", r.metrics?.sharpe_ratio)}`}>{metric("sharpe_ratio", r.metrics?.sharpe_ratio)}</td>
                  <td className={`num r ${metricTone("total_return", r.metrics?.total_return)}`}>{metric("total_return", r.metrics?.total_return)}</td>
                  <td className="num r">{metric("max_drawdown", r.metrics?.max_drawdown)}</td>
                </tr>
              ))}
              {top.length === 0 && <tr><td colSpan={4} className="text-muted">{t("overview.noBacktests")}</td></tr>}
            </tbody>
          </table>
        </section>
        <section className="card overflow-x-auto">
          <div className="flex items-center justify-between px-4 pt-3"><h3 className="font-semibold">{t("overview.recentRuns")}</h3><Link className="text-accent" to="/runs">{t("overview.allRuns")}</Link></div>
          <table className="grid">
            <thead><tr><th>{t("overview.colRun")}</th><th>{t("overview.colAlpha")}</th><th>{t("overview.colDataset")}</th><th>{t("overview.colState")}</th><th className="r">{t("overview.colSharpe")}</th><th>{t("overview.colWhen")}</th></tr></thead>
            <tbody>
              {(runs.data?.runs ?? []).map((r) => (
                <tr key={r.id}>
                  <td><Link className="mono text-accent" to={`/runs/${r.id}`}>{r.id}</Link></td>
                  <td>{r.alpha}</td>
                  <td className="text-muted">{r.dataset}</td>
                  <td><Badge kind={r.state === "succeeded" ? "up" : r.state === "failed" ? "down" : ""}>{r.state}</Badge></td>
                  <td className="num r">{num((r.metrics as Record<string, number | null> | null)?.sharpe_ratio)}</td>
                  <td className="whitespace-nowrap text-muted">{ago(r.created)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
      <section className="card p-4">
        <div className="mb-2 flex items-center justify-between"><h3 className="font-semibold">{t("overview.marketData")}</h3><Link className="text-accent" to="/ohlcv">{t("overview.ohlcvStore")}</Link></div>
        <div className="flex flex-wrap gap-2">
          {(catalog.data?.markets ?? []).map((m) => <Link key={m.value} to="/ohlcv" className="chip">{m.value} <b className="text-fg">{m.instruments}</b> {t("overview.instrumentsBars", { rows: m.rows.toLocaleString() })}</Link>)}
          {catalog.data?.rows === 0 && <span className="text-muted">{t("overview.storeEmpty")} <Link className="text-accent" to="/datasets/download">{t("overview.downloadData")}</Link>.</span>}
        </div>
      </section>
    </Page>
  );
}
