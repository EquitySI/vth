import { Link } from "react-router-dom";
import { useDatasets, useLibrary, useOhlcvCatalog, useRuns } from "../api/hooks";
import { useJobs } from "../api/jobs";
import { Page } from "../components/Layout";
import { Badge, Stat } from "../components/ui";
import { ago, metric, metricTone, num } from "../lib/format";

export function Overview() {
  const runs = useRuns({ page: 1, page_size: 8 });
  const lib = useLibrary();
  const datasets = useDatasets();
  const catalog = useOhlcvCatalog();
  const jobs = useJobs();
  const rows = lib.data ?? [];
  const top = rows.filter((r) => r.metrics?.sharpe_ratio != null).sort((a, b) => (b.metrics!.sharpe_ratio ?? 0) - (a.metrics!.sharpe_ratio ?? 0)).slice(0, 6);
  const live = jobs.filter((j) => j.kind === "live" && j.state === "running").length;
  return (
    <Page title="Overview" sub="Research on the data you hold: alphas, their backtests and the bars behind them.">
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-6">
        <Link to="/alphas"><Stat label="Alphas">{rows.length}</Stat></Link>
        <Link to="/alphas?runs=with"><Stat label="With a backtest">{rows.filter((r) => r.succeeded > 0).length}</Stat></Link>
        <Link to="/runs"><Stat label="Runs">{runs.data?.total ?? 0}</Stat></Link>
        <Link to="/datasets"><Stat label="Datasets">{datasets.data?.length ?? 0}</Stat></Link>
        <Link to="/ohlcv"><Stat label="OHLCV bars">{(catalog.data?.rows ?? 0).toLocaleString()}</Stat></Link>
        <Link to="/datasets"><Stat label="Live feeds" tone={live ? "up" : ""}>{live}</Stat></Link>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <section className="card overflow-x-auto">
          <div className="flex items-center justify-between px-4 pt-3"><h3 className="font-semibold">Best by Sharpe</h3><Link className="text-accent" to="/alphas">All alphas →</Link></div>
          <table className="grid">
            <thead><tr><th>Alpha</th><th className="r">Sharpe</th><th className="r">Return</th><th className="r">Max DD</th></tr></thead>
            <tbody>
              {top.map((r) => (
                <tr key={r.name}>
                  <td><Link className="font-medium text-accent" to={`/alphas?open=${r.name}`}>{r.name}</Link><div className="text-xs text-faint">{r.last_run?.dataset} · {r.last_run?.profile}</div></td>
                  <td className={`num r ${metricTone("sharpe_ratio", r.metrics?.sharpe_ratio)}`}>{metric("sharpe_ratio", r.metrics?.sharpe_ratio)}</td>
                  <td className={`num r ${metricTone("total_return", r.metrics?.total_return)}`}>{metric("total_return", r.metrics?.total_return)}</td>
                  <td className="num r">{metric("max_drawdown", r.metrics?.max_drawdown)}</td>
                </tr>
              ))}
              {top.length === 0 && <tr><td colSpan={4} className="text-muted">No backtests yet. Open an alpha and run one.</td></tr>}
            </tbody>
          </table>
        </section>
        <section className="card overflow-x-auto">
          <div className="flex items-center justify-between px-4 pt-3"><h3 className="font-semibold">Recent runs</h3><Link className="text-accent" to="/runs">All runs →</Link></div>
          <table className="grid">
            <thead><tr><th>Run</th><th>Alpha</th><th>Dataset</th><th>State</th><th className="r">Sharpe</th><th>When</th></tr></thead>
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
        <div className="mb-2 flex items-center justify-between"><h3 className="font-semibold">Market data</h3><Link className="text-accent" to="/ohlcv">OHLCV store →</Link></div>
        <div className="flex flex-wrap gap-2">
          {(catalog.data?.markets ?? []).map((m) => <Link key={m.value} to="/ohlcv" className="chip">{m.value} <b className="text-fg">{m.instruments}</b> instruments · {m.rows.toLocaleString()} bars</Link>)}
          {catalog.data?.rows === 0 && <span className="text-muted">The store is empty. <Link className="text-accent" to="/datasets/download">Download data</Link>.</span>}
        </div>
      </section>
    </Page>
  );
}
