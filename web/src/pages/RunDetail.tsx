import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, unwrap } from "../api/client";
import { useEquity, useRun } from "../api/hooks";
import { Chart } from "../components/Chart";
import { Page } from "../components/Layout";
import { MetricsGrid } from "../components/MetricsGrid";

export function RunDetail() {
  const { id } = useParams();
  const run = useRun(id);
  const equity = useEquity(id);
  const [page, setPage] = useState(1);
  const trades = useQuery({
    queryKey: ["trades", id, page],
    enabled: !!id,
    queryFn: () =>
      unwrap(api.GET("/api/v1/runs/{run_id}/trades", { params: { path: { run_id: id! }, query: { page, page_size: 25 } } })) as Promise<{
        total: number;
        columns: string[];
        rows: (string | number | null)[][];
      }>,
  });

  const eq = equity.data;
  const lines = useMemo(
    () => (eq ? [{ name: "Equity", color: "#4c8dff", area: true, times: eq.datetime as string[], values: eq.equity as number[] }] : []),
    [eq],
  );
  const dd = useMemo(
    () => (eq ? [{ name: "Drawdown", color: "#ff6b6b", area: true, times: eq.datetime as string[], values: eq.drawdown as number[] }] : []),
    [eq],
  );
  const exposure = useMemo(
    () => (eq ? [{ name: "Gross exposure", color: "#f5b84b", times: eq.datetime as string[], values: eq.gross_exposure as number[] }] : []),
    [eq],
  );

  if (run.isLoading) return <Page title="Run">Loading…</Page>;
  if (!run.data) return <Page title="Run">Not found.</Page>;
  const r = run.data;
  const request = r.request as { alpha?: string; params?: Record<string, unknown> };

  return (
    <Page
      title={`Run ${r.id}`}
      actions={
        r.alpha && (
          <Link className="btn" to={`/alphas/${r.alpha}`}>
            Open alpha
          </Link>
        )
      }
    >
      <div className="mb-4 text-sm text-muted">
        {r.alpha} · {r.dataset} · {r.profile} · {r.created} · {r.duration_ms} ms · {r.state}
        {request.params && Object.keys(request.params).length > 0 && ` · ${JSON.stringify(request.params)}`}
      </div>
      {r.error && <pre className="mb-4 whitespace-pre-wrap text-sm text-bad">{r.error}</pre>}
      <MetricsGrid metrics={r.metrics} />
      <div className="card mt-4 p-3"><div className="mb-1 text-xs text-muted">Equity</div><Chart lines={lines} height={280} /></div>
      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <div className="card p-3"><div className="mb-1 text-xs text-muted">Drawdown</div><Chart lines={dd} height={180} /></div>
        <div className="card p-3"><div className="mb-1 text-xs text-muted">Gross exposure</div><Chart lines={exposure} height={180} /></div>
      </div>
      <div className="card mt-4 overflow-hidden">
        <div className="px-3 py-2 text-xs text-muted">Trades ({trades.data?.total ?? 0})</div>
        <table className="grid">
          <thead><tr>{(trades.data?.columns ?? []).map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {(trades.data?.rows ?? []).map((row, i) => (
              <tr key={i}>{row.map((v, j) => <td key={j}>{typeof v === "number" ? Number(v.toFixed(6)) : String(v ?? "")}</td>)}</tr>
            ))}
          </tbody>
        </table>
        <div className="flex justify-end gap-2 p-2">
          <button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>Prev</button>
          <button className="btn" disabled={page * 25 >= (trades.data?.total ?? 0)} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      </div>
      <details className="card mt-4 p-3 text-sm">
        <summary className="cursor-pointer text-muted">Diagnostics and request</summary>
        <pre className="mt-2 overflow-auto text-xs">{JSON.stringify({ diagnostics: r.diagnostics, request: r.request, events: r.events }, null, 2)}</pre>
      </details>
    </Page>
  );
}
