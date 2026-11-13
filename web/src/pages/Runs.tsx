import { useMutation } from "@tanstack/react-query";
import { GitCompare } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, unwrap } from "../api/client";
import { type RunsFilter, useRuns } from "../api/hooks";
import { Chart } from "../components/Chart";
import { Page } from "../components/Layout";

const COLORS = ["#4c8dff", "#3ecf8e", "#f5b84b", "#ff6b6b", "#b48cff", "#4dd0e1"];
const pct = (v: unknown) => (typeof v === "number" ? `${(v * 100).toFixed(2)}%` : "n/a");
const num = (v: unknown) => (typeof v === "number" ? v.toFixed(2) : "n/a");

export function Runs() {
  const [filter, setFilter] = useState<RunsFilter>({ page: 1, page_size: 20 });
  const runs = useRuns(filter);
  const [selected, setSelected] = useState<string[]>([]);
  const compare = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/api/v1/runs/compare", { body: { run_ids: selected, max_points: 1500 } })),
  });

  const lines = useMemo(() => {
    const eq = compare.data?.equity as Record<string, (string | number | null)[]> | undefined;
    if (!eq) return [];
    return selected.map((id, i) => ({
      name: id,
      color: COLORS[i % COLORS.length]!,
      times: eq.datetime as string[],
      values: (eq[id] ?? []) as (number | null)[],
    }));
  }, [compare.data, selected]);

  const toggle = (id: string) =>
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id].slice(-6)));

  return (
    <Page
      title="Runs"
      actions={
        <button className="btn" disabled={selected.length < 2} onClick={() => compare.mutate()}>
          <GitCompare size={14} /> Compare ({selected.length})
        </button>
      }
    >
      <div className="mb-3 flex gap-2">
        <input className="input w-48" placeholder="alpha" onChange={(e) => setFilter({ ...filter, alpha: e.target.value || undefined, page: 1 })} />
        <select className="input w-40" onChange={(e) => setFilter({ ...filter, state: e.target.value || undefined, page: 1 })}>
          <option value="">any state</option>
          <option>succeeded</option><option>failed</option><option>running</option><option>cancelled</option>
        </select>
      </div>
      {lines.length > 0 && (
        <div className="card mb-4 p-3"><Chart lines={lines} height={280} /></div>
      )}
      <div className="card overflow-hidden">
        <table className="grid">
          <thead>
            <tr><th /><th>Run</th><th>Alpha</th><th>Dataset</th><th>Return</th><th>Sharpe</th><th>Max DD</th><th>Trades</th><th>State</th><th>Created</th></tr>
          </thead>
          <tbody>
            {(runs.data?.runs ?? []).map((r) => (
              <tr key={r.id}>
                <td><input type="checkbox" checked={selected.includes(r.id)} onChange={() => toggle(r.id)} /></td>
                <td><Link className="text-accent" to={`/runs/${r.id}`}>{r.id}</Link></td>
                <td>{r.alpha}</td>
                <td className="text-muted">{r.dataset}</td>
                <td className={(r.metrics?.total_return as number) >= 0 ? "text-good" : "text-bad"}>{pct(r.metrics?.total_return)}</td>
                <td>{num(r.metrics?.sharpe_ratio)}</td>
                <td>{pct(r.metrics?.max_drawdown)}</td>
                <td>{num(r.metrics?.trades)}</td>
                <td className={r.state === "failed" ? "text-bad" : "text-muted"} title={r.error ?? ""}>{r.state}</td>
                <td className="text-muted">{r.created}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-3 flex items-center justify-between text-sm text-muted">
        <span>{runs.data?.total ?? 0} runs</span>
        <span className="flex gap-2">
          <button className="btn" disabled={(filter.page ?? 1) <= 1} onClick={() => setFilter({ ...filter, page: (filter.page ?? 1) - 1 })}>Prev</button>
          <button className="btn" disabled={(runs.data?.runs.length ?? 0) < (filter.page_size ?? 20)} onClick={() => setFilter({ ...filter, page: (filter.page ?? 1) + 1 })}>Next</button>
        </span>
      </div>
    </Page>
  );
}
