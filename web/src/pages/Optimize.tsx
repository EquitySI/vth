import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { errorText } from "../api/client";
import { getRun, optimizationSteps, optimizePreview, runsList, startBacktest, startOptimize } from "../api/commands";
import { cancelJob } from "../api/jobs";
import { type RiskForm, RiskPanel, riskBody } from "../components/RiskPanel";
import { useAlphas, useDatasets, useProfiles } from "../api/hooks";
import { useJobStream } from "../api/sse";
import { Heatmap } from "../components/Heatmap";
import { JobProgress } from "../components/JobProgress";
import { RerunToggle, ReusedNotice } from "../components/RerunControl";
import { Page } from "../components/Layout";
import { WALK_DEFAULT, type WalkForm, WalkForwardFields, WalkForwardPanel, walkBody, walkOf, walkProblem } from "../components/WalkForward";
import { rich, useI18n } from "../lib/i18n";

// Every metric of Spec 10 section 5, the objectives the optimizer accepts.
const OBJECTIVES = [
  "total_return", "cagr", "annual_volatility", "sharpe_ratio", "sortino_ratio", "max_drawdown",
  "max_drawdown_days", "calmar_ratio", "var_95", "trades", "round_trips", "win_rate",
  "profit_factor", "avg_win_loss_ratio", "turnover", "avg_gross_exposure", "avg_net_exposure",
  "fees_paid", "fee_rate",
];
// The largest experiment file the CLI reads on standard input (`vth optimize --experiment -`).
const EXPERIMENT_MAX_BYTES = 65_536;
type Split = "fraction" | "date" | "off";
const fmt = (v: unknown, na: string, digits = 3) => (typeof v === "number" ? v.toFixed(digits) : na);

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
  const { t } = useI18n();
  const na = t("shared.na");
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
  const [minTrades, setMinTrades] = useState(10);
  const [topK, setTopK] = useState("");
  const [testFrac, setTestFrac] = useState(0.3);
  const [split, setSplit] = useState<Split>("fraction");
  const [testStart, setTestStart] = useState("");
  const [jobs, setJobs] = useState("");
  const [experiment, setExperiment] = useState<{ name: string; text: string } | null>(null);
  const [constraint, setConstraint] = useState("");
  const [grid, setGrid] = useState<Record<string, string>>({});
  const [risk, setRisk] = useState<RiskForm>({});
  const [walk, setWalk] = useState<WalkForm>(WALK_DEFAULT);
  const [rerun, setRerun] = useState(false);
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

  const jobsInvalid = jobs.trim() !== "" && !(Number.isInteger(Number(jobs)) && Number(jobs) >= 1);
  const dateMissing = !walk.enabled && split === "date" && testStart === "";
  const formBody = useMemo(
    () => ({
      alpha,
      dataset,
      profile,
      objective,
      risk: riskBody(risk),
      min_trades: minTrades,
      test_frac: !walk.enabled && split === "fraction" ? testFrac : undefined,
      test_start: !walk.enabled && split === "date" && testStart ? testStart : undefined,
      no_split: !walk.enabled && split === "off",
      walk_forward: walkBody(walk),
      top_k_artifacts: topK.trim() === "" ? undefined : Number(topK),
      constraint: constraint || null,
      jobs: jobs.trim() === "" || jobsInvalid ? undefined : Number(jobs),
      grid: Object.fromEntries(Object.entries(grid).filter(([, v]) => v.trim() !== "")),
    }),
    [alpha, dataset, profile, objective, minTrades, testFrac, split, testStart, jobs, jobsInvalid, topK, constraint, grid, risk, walk],
  );
  // A loaded experiment file is the whole request: its settings are used as written.
  const body = experiment ? { experiment: experiment.text } : formBody;
  const ready = experiment !== null || (!!alpha && !!dataset && Object.keys(formBody.grid).length > 0);

  const loadExperiment = async (input: HTMLInputElement) => {
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    if (file.size > EXPERIMENT_MAX_BYTES) {
      setError(t("optimize.experimentTooLarge", { name: file.name }));
      return;
    }
    setError("");
    setExperiment({ name: file.name, text: await file.text() });
  };

  const preview = useQuery({
    queryKey: ["opt-preview", body],
    enabled: ready,
    queryFn: () => optimizePreview(body),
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
      setJobId(startOptimize({ ...body, rerun }, `optimize ${experiment ? experiment.name : alpha}`));
    } catch (e) {
      setError(errorText(e));
    }
  };

  const run = useQuery({
    queryKey: ["optimization", id],
    enabled: !!id,
    queryFn: () => getRun(id!),
  });
  const results = useQuery({
    queryKey: ["optimization-results", id, sort],
    enabled: !!id,
    queryFn: () => optimizationSteps(id!, sort, 500),
  });
  const past = useQuery({
    queryKey: ["runs", "optimization"],
    queryFn: () => runsList({ kind: "optimization", page_size: 20 }),
  });

  const summary = run.data?.metrics as Record<string, unknown> | null | undefined;
  const walked = walkOf(summary);
  const walkInvalid = experiment ? null : walkProblem(walk);
  const formInvalid = !experiment && (jobsInvalid || dateMissing);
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
    startBacktest(
      { alpha: run.data?.alpha ?? alpha, dataset: run.data?.dataset ?? dataset, profile: run.data?.profile ?? profile, params },
      `backtest ${run.data?.alpha ?? alpha}`,
      (job) => {
        const runId = job.result?.run_id as string | undefined;
        if (job.state === "succeeded" && runId) nav(`/runs/${runId}`);
      },
    );
  };

  return (
    <Page title={t("nav.optimize")}>
      <div className="grid gap-4 xl:grid-cols-[22rem_1fr]">
        <div className="card space-y-3 p-4">
          <Field label={t("optimize.experimentFile")}>
            <input className="input" type="file" accept=".yaml,.yml" onChange={(e) => void loadExperiment(e.currentTarget)} />
          </Field>
          {experiment && (
            <div className="space-y-1 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate font-mono" title={experiment.name}>{experiment.name}</span>
                <button className="btn" onClick={() => setExperiment(null)}>{t("optimize.experimentClear")}</button>
              </div>
              <div className="text-xs text-muted">{t("optimize.experimentNote")}</div>
              <details>
                <summary className="cursor-pointer text-xs text-muted">{experiment.name}</summary>
                <pre className="max-h-64 overflow-auto whitespace-pre-wrap font-mono text-xs">{experiment.text}</pre>
              </details>
            </div>
          )}
          <fieldset className="min-w-0 space-y-3" disabled={experiment !== null}>
            <Field label={t("shared.alpha")}>
              <select className="input" value={alpha} onChange={(e) => { setAlpha(e.target.value); setGrid({}); }}>
                {(alphas.data ?? []).filter((a) => !a.error).map((a) => <option key={a.name}>{a.name}</option>)}
              </select>
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label={t("shared.dataset")}>
                <select className="input" value={dataset} onChange={(e) => setDataset(e.target.value)}>
                  {(datasets.data ?? []).map((d) => <option key={d.id}>{d.id}</option>)}
                </select>
              </Field>
              <Field label={t("shared.profile")}>
                <select className="input" value={profile} onChange={(e) => setProfile(e.target.value)}>
                  {(profiles.data ?? []).filter((p) => p.valid).map((p) => <option key={p.id}>{p.id}</option>)}
                </select>
              </Field>
            </div>
            <div>
              <div className="mb-1 text-xs font-medium uppercase text-muted">{t("optimize.grid")}</div>
              <div className="space-y-1.5">
                {(spec?.params ?? []).filter((p) => p.type === "int" || p.type === "float" || p.type === "bool").map((p) => (
                  <label key={p.name} className="flex items-center gap-2 text-sm">
                    <span className="w-24 shrink-0 truncate" title={p.name}>{p.name}</span>
                    <input
                      className="input"
                      placeholder={p.type === "bool" ? "[true,false]" : t("optimize.gridPlaceholder", { default: String(p.default) })}
                      value={grid[p.name] ?? ""}
                      onChange={(e) => setGrid({ ...grid, [p.name]: e.target.value })}
                    />
                  </label>
                ))}
              </div>
              <div className="mt-1 text-xs text-muted">{rich(t("optimize.gridHint"))}</div>
            </div>
            <Field label={t("optimize.constraint")}>
              <input className="input" placeholder="fast_span < slow_span" value={constraint} onChange={(e) => setConstraint(e.target.value)} />
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label={t("optimize.objective")}>
                <select className="input" value={objective} onChange={(e) => setObjective(e.target.value)}>
                  {OBJECTIVES.map((o) => <option key={o}>{o}</option>)}
                </select>
              </Field>
              <Field label={t("optimize.minTrades")}>
                <input className="input" type="number" min={0} value={minTrades} onChange={(e) => setMinTrades(Number(e.target.value))} />
              </Field>
            </div>
            <WalkForwardFields value={walk} onChange={setWalk} />
            {!walk.enabled && (
              <div className="grid grid-cols-2 items-end gap-2">
                <Field label={t("optimize.split")}>
                  <select className="input" value={split} onChange={(e) => setSplit(e.target.value as Split)}>
                    <option value="fraction">{t("optimize.splitFraction")}</option>
                    <option value="date">{t("optimize.splitDate")}</option>
                    <option value="off">{t("optimize.splitOff")}</option>
                  </select>
                </Field>
                {split === "fraction" && (
                  <Field label={t("optimize.testFraction")}>
                    <input className="input" type="number" step={0.05} min={0.05} max={0.7} value={testFrac} onChange={(e) => setTestFrac(Number(e.target.value))} />
                  </Field>
                )}
                {split === "date" && (
                  <Field label={t("optimize.testStart")}>
                    <input className="input" type="date" value={testStart} onChange={(e) => setTestStart(e.target.value)} />
                  </Field>
                )}
                {split === "off" && <span className="pb-1.5 text-sm text-warn">{t("optimize.inSampleOnly")}</span>}
              </div>
            )}
            {dateMissing && !experiment && <div className="text-sm text-bad">{t("optimize.dateMissing")}</div>}
            {walkInvalid && <div className="text-sm text-bad">{t("optimize.walkInvalid", { field: walkInvalid })}</div>}
            <div className="grid grid-cols-2 gap-2">
              <Field label={t("optimize.topK")}>
                <input className="input" type="number" min={0} step={1} placeholder={t("optimize.topKPlaceholder")} title={t("optimize.topKHint")} value={topK} onChange={(e) => setTopK(e.target.value)} />
              </Field>
              <Field label={t("optimize.jobs")}>
                <input className="input" type="number" min={1} step={1} value={jobs} onChange={(e) => setJobs(e.target.value)} />
              </Field>
            </div>
            <div className="text-xs text-muted">{t("optimize.jobsHint")}</div>
            <RiskPanel value={risk} onChange={setRisk} />
          </fieldset>
          <div className={`text-sm ${preview.data?.problem ? "text-bad" : "text-muted"}`}>
            {preview.data ? (preview.data.problem ?? t("optimize.combinations", { n: preview.data.combinations })) : t("optimize.addRange")}
          </div>
          <RerunToggle checked={rerun} onChange={setRerun} disabled={job.state === "queued" || job.state === "running"} />
          <button className="btn btn-primary w-full justify-center" disabled={!preview.data || !!preview.data.problem || preview.data.combinations === 0 || !!walkInvalid || formInvalid} onClick={() => void start()}>
            <Play size={14} /> {t("optimize.run")}
          </button>
          <JobProgress
            view={job}
            onCancel={() => jobId && cancelJob(jobId)}
          />
          <ReusedNotice view={job} />
          {(error || job.error) && <pre className="whitespace-pre-wrap text-sm text-bad">{error || job.error?.message}</pre>}
          {past.data && past.data.runs.length > 0 && (
            <Field label={t("optimize.previous")}>
              <select className="input" value={id ?? ""} onChange={(e) => nav(e.target.value ? `/optimize/${e.target.value}` : "/optimize")}>
                <option value="">—</option>
                {past.data.runs.map((r) => <option key={r.id} value={r.id}>{r.alpha} · {r.created}</option>)}
              </select>
            </Field>
          )}
        </div>

        <div className="min-w-0 space-y-4">
          {!id && <div className="card p-6 text-sm text-muted">{t("optimize.introA")} <b>{t("optimize.introTraining")}</b> {t("optimize.introB")}</div>}
          {id && summary && (
            <div className="card p-4">
              <div className="mb-2 text-sm font-medium">
                {t("optimize.summaryHead", { alpha: String(run.data?.alpha ?? ""), dataset: String(run.data?.dataset ?? ""), objective: String(summary.objective) })}{" "}
                {walked ? t("optimize.summaryWalk", { time: String(summary.split_time).slice(0, 16) }) : summary.in_sample_only ? t("optimize.summaryInSample") : t("optimize.summaryTestFrom", { time: String(summary.split_time).slice(0, 16) })}
                {walked && <Link className="ml-2 text-accent" to={`/runs/${id}`}>{t("optimize.walkOpenCurve")}</Link>}
              </div>
              {!walked && <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                {[
                  [t("optimize.statCombinations"), String(summary.combinations)],
                  [t("optimize.statRankCorr"), fmt(summary.rank_correlation, na, 2)],
                  [t("optimize.statBestTrain"), fmt(summary.best_train, na)],
                  [t("optimize.statBestTest"), fmt(summary.best_test, na)],
                  [t("optimize.statTestPercentile"), summary.test_percentile_of_best == null ? na : `${(Number(summary.test_percentile_of_best) * 100).toFixed(0)}%`],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-md bg-panel2 px-3 py-2"><div className="text-xs text-muted">{label}</div><div className="text-lg font-semibold">{value}</div></div>
                ))}
              </div>}
              {Boolean(summary.warning) && <div className="mt-3 rounded-md border border-warn/50 bg-warn/10 px-3 py-2 text-sm text-warn">{String(summary.warning)}</div>}
            </div>
          )}
          {walked && <WalkForwardPanel walk={walked} objective={String(summary?.objective ?? "")} />}
          {cells.length > 0 && (
            <div className="card p-4">
              <div className="mb-2 text-xs text-muted">{t("optimize.heatCaption", { x: swept[0]!, y: swept[1]! })}</div>
              <Heatmap cells={cells} xLabel={swept[0]!} yLabel={swept[1]!} />
            </div>
          )}
          {id && (
            <div className="card overflow-hidden">
              <div className="flex items-center justify-between px-3 py-2 text-xs text-muted">
                <span>{t("optimize.combinations", { n: results.data?.total ?? 0 })}</span>
                <label>{t("optimize.sortBy")} <select className="input inline-block w-28" value={sort} onChange={(e) => setSort(e.target.value)}>{["rank", "train", "test", "trades"].map((s) => <option key={s}>{s}</option>)}</select></label>
              </div>
              <div className="max-h-[32rem] overflow-auto">
                <table className="grid">
                  <thead><tr><th>#</th><th>{t("optimize.colParams")}</th><th>{t("optimize.colTrain")}</th><th>{t("optimize.colTest")}</th><th>{t("shared.trades")}</th><th /></tr></thead>
                  <tbody>
                    {steps.map((s) => (
                      <tr key={s.index} className={s.eligible ? "" : "opacity-50"}>
                        <td>{s.rank ?? "–"}</td>
                        <td className="font-mono text-xs">{Object.entries(s.params).map(([k, v]) => `${k}=${String(v)}`).join("  ")}</td>
                        <td>{fmt(s.train, na)}</td>
                        <td className={s.test != null && s.test < 0 ? "text-bad" : ""}>{fmt(s.test, na)}</td>
                        <td>{s.trades}</td>
                        <td className="text-right"><button className="text-accent" onClick={() => void backtest(s.params)}>{t("optimize.backtest")}</button></td>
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
