import { useQueryClient } from "@tanstack/react-query";
import { Code2, Plus, Trash2, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText, type Schemas } from "../../api/client";
import { useAlphaSource, useEquity, useRuns } from "../../api/hooks";
import { ago, day, METRIC_LABEL, metric, metricTone, num, pct, tone } from "../../lib/format";
import { recipeOf } from "../../lib/recipe";
import { Chart } from "../Chart";
import { Badge, Empty, Loading, Modal, Stat, Tabs } from "../ui";

type Row = Schemas["LibraryRow"];
type Tab = "overview" | "runs" | "data" | "params" | "code";
const TILES = ["sharpe_ratio", "sortino_ratio", "total_return", "cagr", "max_drawdown", "calmar_ratio", "turnover", "trades", "win_rate", "annual_volatility", "profit_factor"];

function Overview({ row }: { row: Row }) {
  const eq = useEquity(row.metrics_run ?? undefined);
  const lines = useMemo(() => (eq.data ? [{ name: "Equity", color: "#4c8dff", area: true, times: eq.data.datetime as string[], values: eq.data.equity as number[] }] : []), [eq.data]);
  const dd = useMemo(() => (eq.data ? [{ name: "Drawdown", color: "#f26466", area: true, times: eq.data.datetime as string[], values: eq.data.drawdown as number[] }] : []), [eq.data]);
  if (!row.metrics) return <Empty>This alpha has no successful backtest yet. Open it in Alpha Studio and run one.</Empty>;
  return (
    <div className="flex flex-col gap-4">
      <p className="text-muted">
        Metrics of the latest successful backtest <Link className="mono text-accent" to={`/runs/${row.metrics_run}`}>{row.metrics_run}</Link>
        {row.last_run && <> on <b className="text-fg">{row.last_run.dataset}</b> with <b className="text-fg">{row.last_run.profile}</b></>}. In-sample unless you held data out.
      </p>
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        {TILES.map((k) => <Stat key={k} label={METRIC_LABEL[k] ?? k} tone={metricTone(k, row.metrics?.[k])}>{metric(k, row.metrics?.[k])}</Stat>)}
      </div>
      {eq.isLoading ? <Loading label="Loading the equity curve…" /> : (
        <div className="grid gap-3 md:grid-cols-2">
          <div className="card p-3"><div className="mb-1 text-xs text-muted">Equity</div><Chart lines={lines} height={230} /></div>
          <div className="card p-3"><div className="mb-1 text-xs text-muted">Drawdown</div><Chart lines={dd} height={230} percent /></div>
        </div>
      )}
    </div>
  );
}

function RunsTab({ name }: { name: string }) {
  const runs = useRuns({ alpha: name, page: 1, page_size: 50 });
  const rows = runs.data?.runs ?? [];
  if (runs.isLoading) return <Loading />;
  if (!rows.length) return <Empty>No backtests of this alpha yet.</Empty>;
  return (
    <div className="card overflow-x-auto">
      <table className="grid">
        <thead><tr><th>Run</th><th>Dataset</th><th>Profile</th><th>Created</th><th>State</th><th className="r">Sharpe</th><th className="r">Return</th><th className="r">Max DD</th></tr></thead>
        <tbody>
          {rows.map((r) => {
            const m = (r.metrics ?? {}) as Record<string, number | null>;
            return (
              <tr key={r.id}>
                <td><Link className="mono text-accent" to={`/runs/${r.id}`}>{r.id}</Link></td>
                <td>{r.dataset}</td><td className="text-muted">{r.profile}</td>
                <td className="whitespace-nowrap text-muted">{day(r.created)} · {ago(r.created)}</td>
                <td><Badge kind={r.state === "succeeded" ? "up" : r.state === "failed" ? "down" : ""}>{r.state}</Badge></td>
                <td className={`num r ${metricTone("sharpe_ratio", m.sharpe_ratio)}`}>{metric("sharpe_ratio", m.sharpe_ratio)}</td>
                <td className={`num r ${metricTone("total_return", m.total_return)}`}>{metric("total_return", m.total_return)}</td>
                <td className="num r">{metric("max_drawdown", m.max_drawdown)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function DataTab({ data }: { data: unknown }) {
  const r = recipeOf(data);
  if (!r) return <Empty>This alpha has no data recipe: it runs on a dataset you pick.</Empty>;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-muted">When a run names no dataset, <code>df</code> is built from the OHLCV store with this recipe (the <code>data=</code> block of the code).</p>
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <Stat label="Instruments">{r.instruments.length}</Stat><Stat label="Bar size">{r.interval ?? "stored"}</Stat><Stat label="Clock"><span className="text-sm">{r.align_to ?? "none"}</span></Stat><Stat label="Period"><span className="text-sm">{r.start ?? "all"} → {r.end ?? "now"}</span></Stat>
      </div>
      <div className="card overflow-x-auto"><table className="grid"><thead><tr><th>Instrument</th><th>Read at</th><th>Role</th></tr></thead><tbody>
        {r.instruments.map((n) => <tr key={n}><td className="font-medium">{n}</td><td>{r.read_at?.[n] ?? r.interval ?? "stored size"}</td><td>{n === r.align_to ? <Badge kind="accent">clock</Badge> : <span className="text-muted">stamped on the clock</span>}</td></tr>)}
      </tbody></table></div>
    </div>
  );
}

function CodeTab({ name }: { name: string }) {
  const src = useAlphaSource(name);
  if (src.isLoading) return <Loading />;
  const lines = (src.data?.source ?? "").split("\n");
  return (
    <pre className="card max-h-[60vh] overflow-auto p-3 font-mono text-xs leading-5">
      {lines.map((l, i) => <div key={i}><span className="mr-3 inline-block w-7 select-none text-right text-faint">{i + 1}</span>{l}</div>)}
    </pre>
  );
}

/** One alpha in a dialog: its latest metrics and curves, every run, its parameters and its code. */
export function Dossier({ row, inPool, onPool, onClose, onDeleted }: { row: Row; inPool: boolean; onPool: (add: boolean) => void; onClose: () => void; onDeleted: () => void }) {
  const [tab, setTab] = useState<Tab>("overview");
  const [error, setError] = useState("");
  const qc = useQueryClient();
  const remove = async () => {
    if (!confirm(`Delete ${row.name}? The file is removed; its runs stay in Runs.`)) return;
    try {
      await api.DELETE("/api/v1/alphas/{name}", { params: { path: { name: row.name } } });
      await qc.invalidateQueries({ queryKey: ["library"] });
      onDeleted();
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <Modal
      width={1100}
      onClose={onClose}
      title={<span className="flex flex-wrap items-center gap-2"><Code2 size={16} className="text-accent" />{row.name}{row.last_run?.profile && <Badge kind="accent">{row.last_run.profile}</Badge>}{row.last_run?.dataset && <Badge>{row.last_run.dataset}</Badge>}</span>}
      footer={<><button className="btn text-bad" onClick={() => void remove()}><Trash2 size={13} /> Delete</button><span className="flex-1" /><button className="btn" onClick={onClose}>Close</button></>}
    >
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p>{row.description || <span className="text-faint">No description.</span>}</p>
          <p className="mono mt-1 text-xs text-faint">{row.file} · changed {row.modified ? ago(row.modified) : "–"} · {row.runs} run{row.runs === 1 ? "" : "s"}</p>
        </div>
        <div className="flex gap-2">
          <button className={`btn ${inPool ? "" : "btn-primary"}`} onClick={() => onPool(!inPool)}>{inPool ? <><X size={13} /> Remove from pool</> : <><Plus size={13} /> Add to pool</>}</button>
          <Link className="btn" to={`/alphas/${row.name}`}><Code2 size={13} /> Open in Studio</Link>
        </div>
      </div>
      {row.error && <pre className="mb-3 whitespace-pre-wrap rounded-lg bg-bad-bg p-3 text-bad">{row.error}</pre>}
      {error && <pre className="mb-3 whitespace-pre-wrap text-bad">{error}</pre>}
      <div className="mb-4"><Tabs<Tab> value={tab} onChange={setTab} options={[{ id: "overview", label: "Overview" }, { id: "runs", label: "Runs", n: row.runs }, ...(recipeOf(row.data) ? [{ id: "data" as Tab, label: "Data" }] : []), { id: "params", label: "Parameters", n: row.params.length }, { id: "code", label: "Code" }]} /></div>
      {tab === "overview" && <Overview row={row} />}
      {tab === "runs" && <RunsTab name={row.name} />}
      {tab === "params" && (row.params.length === 0 ? <Empty>This alpha has no parameters.</Empty> : (
        <div className="card overflow-x-auto"><table className="grid"><thead><tr><th>Parameter</th><th>Type</th><th>Default</th><th>Choices</th></tr></thead><tbody>
          {row.params.map((p) => <tr key={p.name}><td className="mono font-medium">{p.name}</td><td className="text-muted">{p.type}</td><td className="num">{JSON.stringify(p.default)}</td><td className="text-muted">{p.choices?.join(", ") ?? "–"}</td></tr>)}
        </tbody></table></div>
      ))}
      {tab === "data" && <DataTab data={row.data} />}
      {tab === "code" && <CodeTab name={row.name} />}
    </Modal>
  );
}
export { num, pct, tone };
