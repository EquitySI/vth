import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, errorText, unwrap } from "../api/client";
import { useAlphas, useDatasets, useProfiles } from "../api/hooks";
import { useJobStream } from "../api/sse";
import { Heatmap } from "../components/Heatmap";
import { JobProgress } from "../components/JobProgress";
import { Page } from "../components/Layout";

const OBJECTIVES = ["sharpe_ratio", "sortino_ratio", "calmar_ratio", "total_return", "cagr", "profit_factor", "win_rate"];
const fmt = (v: unknown, digits = 3) => (typeof v === "number" ? v.toFixed(digits) : "n/a");

interface Step {
  index: number;
  rank: number | null;
  params: Record<string, unknown>;
  train: number | null;
  test: number | null;
  trades: number;
  eligible: boolean;
}

export function Optimize() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const alphas = useAlphas();
  const datasets = useDatasets();
  const profiles = useProfiles();
  const [alpha, setAlpha] = useState("");
  const [dataset, setDataset] = useState("");
  const [profile, setProfile] = useState("binance_spot");
  const [objective, setObjective] = useState("sharpe_ratio");
  const [minTrades, setMinTrades] = useState(5);
  const [testFrac, setTestFrac] = useState(0.3);
  const [noSplit, setNoSplit] = useState(false);
  const [constraint, setConstraint] = useState("");
  const [grid, setGrid] = useState<Record<string, string>>({});
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [sort, setSort] = useState("rank");

  const spec = alphas.data?.find((a) => a.name === alpha);
  useEffect(() => {
    if (!alpha && alphas.data?.length) setAlpha(alphas.data[0]!.name);
  }, [alphas.data, alpha]);
  useEffect(() => {
    if (!dataset && datasets.data?.length) setDataset(datasets.data[0]!.id);
  }, [datasets.data, dataset]);
  useEffect(() => setGrid({}), [alpha]);

  const body = useMemo(
    () => ({
      alpha,
      dataset,
      profile,
      objective,
      min_trades: minTrades,
      test_frac: testFrac,
      no_split: noSplit,
      constraint: constraint || null,
      grid: Object.fromEntries(Object.entries(grid).filter(([, v]) => v.trim() !== "")),
    }),
    [alpha, dataset, profile, objective, minTrades, testFrac, noSplit, constraint, grid],
  );

  const preview = useQuery({
    queryKey: ["opt-preview", body],
    enabled: !!alpha && !!dataset && Object.keys(body.grid).length > 0,
    queryFn: () => unwrap(api.POST("/api/v1/optimizations/preview", { body })),
    staleTime: 0,
  });

  const job = useJobStream(jobId, (v) => {
    const run = v.result?.run_id as string | undefined;
    void qc.invalidateQueries({ queryKey: ["runs"] });
    if (v.state === "succeeded" && run) nav(`/optimize/${run}`);
  });

  const start = async () => {
    setError("");
    try {
      const r = await unwrap(api.POST("/api/v1/optimizations", { body }));
      setJobId(r.job_id);
    } catch (e) {
      setError(errorText(e));
    }
  };

  const run = useQuery({
    queryKey: ["optimization", id],
    enabled: !!id,
    queryFn: () => unwrap(api.GET("/api/v1/optimizations/{run_id}", { params: { path: { run_id: id! } } })),
  });
  const results = useQuery({
    queryKey: ["optimization-results", id, sort],
    enabled: !!id,
    queryFn: () =>
      unwrap(api.GET("/api/v1/optimizations/{run_id}/results", { params: { path: { run_id: id! }, query: { sort, page_size: 500 } } })),
  });
  const past = useQuery({
    queryKey: ["runs", "optimization"],
    queryFn: () => unwrap(api.GET("/api/v1/runs", { params: { query: { kind: "optimization", page_size: 20 } } })),
  });

  const summary = run.data?.metrics as Record<string, unknown> | null | undefined;
  const steps = (results.data?.steps ?? []) as unknown as Step[];
  const swept = Object.keys((run.data?.request as { grid?: Record<string, unknown> } | undefined)?.grid ?? {});
  const cells = useMemo(
    () =>
      swept.length === 2
        ? steps.map((s) => ({ x: s.params[swept[0]!] as number, y: s.params[swept[1]!] as number, value: s.train, test: s.test }))
        : [],
    [steps, swept],
  );

  const backtest = async (params: Record<string, unknown>) => {
    const r = await unwrap(
      api.POST("/api/v1/backtests", {
        body: { alpha: run.data?.alpha ?? alpha, dataset: run.data?.dataset ?? dataset, profile: run.data?.profile ?? profile, params },
      }),
    );
    for (let i = 0; i < 100; i++) {
      const j = await unwrap(api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: r.job_id } } }));
      if (["succeeded", "failed", "cancelled"].includes(j.state)) break;
      await new Promise((ok) => setTimeout(ok, 300));
    }
    nav(`/runs/${r.run_id}`);
  };

  return (
    <Page title="Optimize">
      <div className="grid gap-4 xl:grid-cols-[22rem_1fr]">
        <div className="card space-y-3 p-4">
          <Field label="Alpha">
            <select className="input" value={alpha} onChange={(e) => setAlpha(e.target.value)}>
              {(alphas.data ?? []).filter((a) => !a.error).map((a) => <option key={a.name}>{a.name}</option>)}
            </select>
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Dataset">
              <select className="input" value={dataset} onChange={(e) => setDataset(e.target.value)}>
                {(datasets.data ?? []).map((d) => <option key={d.id}>{d.id}</option>)}
              </select>
            </Field>
            <Field label="Profile">
              <select className="input" value={profile} onChange={(e) => setProfile(e.target.value)}>
                {(profiles.data ?? []).filter((p) => p.valid).map((p) => <option key={p.id}>{p.id}</option>)}
              </select>
            </Field>
          </div>
          <div>
            <div className="mb-1 text-xs font-medium uppercase text-muted">Grid</div>
            <div className="space-y-1.5">
              {(spec?.params ?? []).filter((p) => p.type === "int" || p.type === "float" || p.type === "bool").map((p) => (
                <label key={p.name} className="flex items-center gap-2 text-sm">
                  <span className="w-24 shrink-0 truncate" title={p.name}>{p.name}</span>
                  <input
                    className="input"
                    placeholder={p.type === "bool" ? "[true,false]" : `${p.default}  or  8..16:2`}
                    value={grid[p.name] ?? ""}
                    onChange={(e) => setGrid({ ...grid, [p.name]: e.target.value })}
                  />
                </label>
              ))}
            </div>
            <div className="mt-1 text-xs text-muted">List <code>[8,10,12]</code>, range <code>8..16:2</code>, or one value. Empty = keep the default.</div>
          </div>
          <Field label="Constraint">
            <input className="input" placeholder="fast_span < slow_span" value={constraint} onChange={(e) => setConstraint(e.target.value)} />
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Objective">
              <select className="input" value={objective} onChange={(e) => setObjective(e.target.value)}>
                {OBJECTIVES.map((o) => <option key={o}>{o}</option>)}
              </select>
            </Field>
            <Field label="Min trades">
              <input className="input" type="number" min={0} value={minTrades} onChange={(e) => setMinTrades(Number(e.target.value))} />
            </Field>
          </div>
          <div className="grid grid-cols-2 items-end gap-2">
            <Field label="Test fraction">
              <input className="input" type="number" step={0.05} min={0.05} max={0.7} disabled={noSplit} value={testFrac} onChange={(e) => setTestFrac(Number(e.target.value))} />
            </Field>
            <label className="flex items-center gap-2 pb-1.5 text-sm"><input type="checkbox" checked={noSplit} onChange={(e) => setNoSplit(e.target.checked)} /> in-sample only</label>
          </div>
          <div className={`text-sm ${preview.data?.problem ? "text-bad" : "text-muted"}`}>
            {preview.data ? (preview.data.problem ?? `${preview.data.combinations} combinations`) : "Add a range to a parameter."}
          </div>
          <button className="btn btn-primary w-full justify-center" disabled={!preview.data || !!preview.data.problem || preview.data.combinations === 0} onClick={() => void start()}>
            <Play size={14} /> Run optimization
          </button>
          <JobProgress
            view={job}
            onCancel={() => jobId && void api.POST("/api/v1/jobs/{job_id}/cancel", { params: { path: { job_id: jobId } } })}
          />
          {(error || job.error) && <pre className="whitespace-pre-wrap text-sm text-bad">{error || job.error?.message}</pre>}
          {past.data && past.data.runs.length > 0 && (
            <Field label="Previous optimizations">
              <select className="input" value={id ?? ""} onChange={(e) => nav(e.target.value ? `/optimize/${e.target.value}` : "/optimize")}>
                <option value="">—</option>
                {past.data.runs.map((r) => <option key={r.id} value={r.id}>{r.alpha} · {r.created}</option>)}
              </select>
            </Field>
          )}
        </div>

        <div className="min-w-0 space-y-4">
          {!id && <div className="card p-6 text-sm text-muted">Pick a grid and run it. Combinations are ranked by their <b>training</b> objective; the test period is only reported.</div>}
          {id && summary && (
            <div className="card p-4">
              <div className="mb-2 text-sm font-medium">
                {run.data?.alpha} on {run.data?.dataset} · objective {String(summary.objective)} {summary.in_sample_only ? "· in-sample only" : `· test period from ${String(summary.split_time).slice(0, 16)}`}
              </div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                {[
                  ["Combinations", String(summary.combinations)],
                  ["Rank correlation", fmt(summary.rank_correlation, 2)],
                  ["Best (train)", fmt(summary.best_train)],
                  ["Best (test)", fmt(summary.best_test)],
                  ["Test percentile", summary.test_percentile_of_best == null ? "n/a" : `${(Number(summary.test_percentile_of_best) * 100).toFixed(0)}%`],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-md bg-panel2 px-3 py-2"><div className="text-xs text-muted">{label}</div><div className="text-lg font-semibold">{value}</div></div>
                ))}
              </div>
              {Boolean(summary.warning) && <div className="mt-3 rounded-md border border-warn/50 bg-warn/10 px-3 py-2 text-sm text-warn">{String(summary.warning)}</div>}
            </div>
          )}
          {cells.length > 0 && (
            <div className="card p-4">
              <div className="mb-2 text-xs text-muted">Training objective over {swept[0]} × {swept[1]}</div>
              <Heatmap cells={cells} xLabel={swept[0]!} yLabel={swept[1]!} />
            </div>
          )}
          {id && (
            <div className="card overflow-hidden">
              <div className="flex items-center justify-between px-3 py-2 text-xs text-muted">
                <span>{results.data?.total ?? 0} combinations</span>
                <label>sort by <select className="input inline-block w-28" value={sort} onChange={(e) => setSort(e.target.value)}>{["rank", "train", "test", "trades"].map((s) => <option key={s}>{s}</option>)}</select></label>
              </div>
              <div className="max-h-[32rem] overflow-auto">
                <table className="grid">
                  <thead><tr><th>#</th><th>Parameters</th><th>Train</th><th>Test</th><th>Trades</th><th /></tr></thead>
                  <tbody>
                    {steps.map((s) => (
                      <tr key={s.index} className={s.eligible ? "" : "opacity-50"}>
                        <td>{s.rank ?? "–"}</td>
                        <td className="font-mono text-xs">{Object.entries(s.params).map(([k, v]) => `${k}=${String(v)}`).join("  ")}</td>
                        <td>{fmt(s.train)}</td>
                        <td className={s.test != null && s.test < 0 ? "text-bad" : ""}>{fmt(s.test)}</td>
                        <td>{s.trades}</td>
                        <td className="text-right"><button className="text-accent" onClick={() => void backtest(s.params)}>backtest</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    </Page>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-0.5 block text-xs text-muted">{label}</span>
      {children}
    </label>
  );
}
