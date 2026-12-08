import Editor from "@monaco-editor/react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Play, Save, ShieldCheck } from "lucide-react";
import type * as Monaco from "monaco-editor";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { errorText } from "../api/client";
import { lintSource, makeSample, saveAlpha, startBacktest, startCheck as startCheckJob, startCompare } from "../api/commands";
import { cancelJob } from "../api/jobs";
import {
  useAlphas,
  useAlphaSource,
  useDatasets,
  useEquity,
  useLibrary,
  useProfiles,
  useRun,
} from "../api/hooks";
import { rich, useI18n, type MessageKey } from "../lib/i18n";
import { recipeLine, recipeOf } from "../lib/recipe";
import { useResolvedTheme } from "../lib/theme";
import { useJobStream } from "../api/sse";
import { Chart } from "../components/Chart";
import { JobProgress } from "../components/JobProgress";
import { MetricsGrid } from "../components/MetricsGrid";
import { ParamForm } from "../components/ParamForm";
import { RerunToggle, ReusedNotice } from "../components/RerunControl";
import { type RiskForm, RiskPanel, riskBody } from "../components/RiskPanel";
import { monaco } from "../editor/monaco";
import { type Diagnostic, registerProviders, setMarkers } from "../editor/providers";

type Tab = "problems" | "output" | "result";
const TAB_KEY: Record<Tab, MessageKey> = { problems: "studio.tabProblems", output: "studio.tabOutput", result: "studio.tabResult" };

export function Studio() {
  const { t } = useI18n();
  const { name } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const alphas = useAlphas();
  const datasets = useDatasets();
  const profiles = useProfiles();
  const source = useAlphaSource(name);
  const spec = alphas.data?.find((a) => a.name === name);

  const [text, setText] = useState("");
  const [etag, setEtag] = useState("");
  const [dataset, setDataset] = useState("");
  const [profile, setProfile] = useState("binance_spot");
  const [cash, setCash] = useState("");
  const library = useLibrary();
  const resolved = useResolvedTheme();
  const [params, setParams] = useState<Record<string, unknown>>({});
  const [diagnostics, setDiagnostics] = useState<Diagnostic[]>([]);
  // The address names the run shown in Result (`?run=<id>`), so a link and the dock's page context find it again.
  const [query, setQuery] = useSearchParams();
  const urlRun = query.get("run") ?? undefined;
  const [tab, setTab] = useState<Tab>(urlRun ? "result" : "problems");
  const [notice, setNotice] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const [checkId, setCheckId] = useState<string | null>(null);
  const [compareId, setCompareId] = useState<string | null>(null);
  const [risk, setRisk] = useState<RiskForm>({});
  const [rerun, setRerun] = useState(false);
  const editor = useRef<Monaco.editor.IStandaloneCodeEditor | null>(null);

  const dirty = source.data ? text !== source.data.source : false;

  useEffect(() => {
    if (source.data) {
      setText(source.data.source);
      setEtag(source.data.etag);
    }
  }, [source.data]);
  useEffect(() => {
    if (spec) setParams(Object.fromEntries(spec.params.map((p) => [p.name, p.default])));
  }, [spec?.name, spec?.source_hash]); // eslint-disable-line react-hooks/exhaustive-deps
  // open with what this alpha was last run on (its dataset and profile), else the first dataset
  const lastRun = library.data?.find((a) => a.name === name)?.last_run;
  const recipe = recipeOf(spec?.data);
  const prefilled = useRef("");
  useEffect(() => {
    if (!library.data || !alphas.data || !datasets.data || prefilled.current === name) return;
    prefilled.current = name ?? "";
    if (recipe) setDataset(""); // an alpha with a data recipe builds its own panel
    else {
      const known = datasets.data.some((d) => d.id === lastRun?.dataset);
      setDataset(known ? lastRun!.dataset! : (datasets.data[0]?.id ?? ""));
    }
    if (lastRun?.profile) setProfile(lastRun.profile);
  }, [datasets.data, library.data, alphas.data, lastRun, name, recipe]);
  // capital in the profile's currency: one VN30 contract is about 180 million VND, so 10,000 would never trade
  const currency = String(profiles.data?.find((p) => p.id === profile)?.profile?.currency ?? "");
  const defaultCash = currency === "VND" ? "2000000000" : "10000";
  const capital = cash || defaultCash;
  useEffect(() => {
    registerProviders({ dataset: () => datasetRef.current || undefined });
  }, []);
  const datasetRef = useRef("");
  // completions read the columns of a dataset: the alpha's own panel once it has been built
  const own = `data_${name}`;
  datasetRef.current = dataset || (datasets.data?.some((d) => d.id === own) ? own : "");
  const canRun = !!dataset || !!recipe;

  // Diagnostics while typing (debounced); the server lints without saving.
  useEffect(() => {
    if (!text) return;
    const timer = setTimeout(async () => {
      try {
        const r = await lintSource(text);
        setDiagnostics(r.diagnostics as unknown as Diagnostic[]);
        const model = editor.current?.getModel();
        if (model) setMarkers(model, r.diagnostics as unknown as Diagnostic[]);
      } catch {
        /* the server may be restarting; keep the old markers */
      }
    }, 500);
    return () => clearTimeout(timer);
  }, [text]);

  const save = useCallback(async () => {
    if (!name) return;
    try {
      const r = await saveAlpha(name, editor.current?.getValue() ?? text, etag);
      setEtag(r.etag);
      setDiagnostics(r.diagnostics as unknown as Diagnostic[]);
      setNotice(r.import_error ? t("studio.savedImportError", { error: r.import_error }) : t("studio.saved"));
      await qc.invalidateQueries({ queryKey: ["alphas"] });
      await qc.invalidateQueries({ queryKey: ["alpha-source", name] });
    } catch (e) {
      setNotice(errorText(e));
      setTab("output");
    }
  }, [name, etag, text, qc, t]);

  const job = useJobStream(jobId, (v) => {
    if (v.state === "succeeded") setTab("result");
    else setTab("output");
    void qc.invalidateQueries({ queryKey: ["runs"] });
  });
  const check = useJobStream(checkId, () => setTab("output"));
  const compare = useJobStream(compareId, () => setTab("result"));
  const jobRunId = job.state === "succeeded" ? ((job.result?.run_id as string | undefined) ?? undefined) : undefined;
  // A run that just finished wins; before any run in this visit the one in the address is shown.
  const runId = jobRunId ?? urlRun;
  const run = useRun(runId);
  const equity = useEquity(runId);
  useEffect(() => {
    if (jobRunId && query.get("run") !== jobRunId) {
      const next = new URLSearchParams(query);
      next.set("run", jobRunId);
      setQuery(next, { replace: true });
    }
  }, [jobRunId, query, setQuery]);

  const start = async () => {
    if (!name || !canRun) return;
    setTab("output");
    try {
      setJobId(
        startBacktest(
          { alpha: name, source: text, dataset: dataset || undefined, profile, params, config: { initial_cash: Number(capital) }, risk: riskBody(risk), rerun },
          `backtest ${name}`,
        ),
      );
    } catch (e) {
      setNotice(errorText(e));
    }
  };

  const startCompareRun = () => {
    if (!name || !canRun) return;
    setTab("result");
    setCompareId(
      startCompare(
        { alpha: name, source: text, dataset: dataset || undefined, profile, params, config: { initial_cash: Number(capital) }, risk: riskBody(risk) },
        `compare ${name}`,
      ),
    );
  };

  const startCheck = async () => {
    if (!name || !canRun) return;
    setTab("output");
    try {
      setCheckId(startCheckJob({ alpha: name, dataset: dataset || undefined, profile, params, source: text }, `check ${name}`));
    } catch (e) {
      setNotice(errorText(e));
    }
  };

  const cancel = async () => {
    if (jobId) cancelJob(jobId);
  };

  const stateRef = useRef({ save, start });
  stateRef.current = { save, start };
  const onMount = (ed: Monaco.editor.IStandaloneCodeEditor) => {
    editor.current = ed;
    ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => void stateRef.current.save());
    ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => void stateRef.current.start());
  };

  const errors = diagnostics.filter((d) => d.severity === "error").length;
  const lines = useMemo(
    () =>
      equity.data
        ? [
            {
              name: t("shared.equity"),
              color: "#4c8dff",
              area: true,
              times: equity.data.datetime as string[],
              values: equity.data.equity as number[],
            },
          ]
        : [],
    [equity.data, t],
  );
  const drawdown = useMemo(
    () =>
      equity.data
        ? [
            {
              name: t("shared.drawdown"),
              color: "#ff6b6b",
              area: true,
              times: equity.data.datetime as string[],
              values: equity.data.drawdown as number[],
            },
          ]
        : [],
    [equity.data, t],
  );

  if (!name) return <AlphaPicker onPick={(n) => nav(`/alphas/${n}`)} />;

  return (
    <div className="flex h-full flex-col overflow-auto md:flex-row md:overflow-hidden">
      <div className="flex min-h-[32rem] min-w-0 flex-1 flex-col md:min-h-0">
        <div className="flex items-center justify-between border-b border-line px-4 py-2">
          <div className="flex items-center gap-2">
            <Link to="/alphas" className="text-muted hover:text-fg">{t("nav.alphas")}</Link>
            <span className="text-muted">/</span>
            <span className="font-medium">{name}.py</span>
            <span className={`text-xs ${dirty ? "text-warn" : "text-good"}`}>
              {dirty ? t("studio.unsaved") : t("studio.savedState")}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted">{notice}</span>
            <button className="btn" onClick={() => void save()} disabled={!dirty} title="Ctrl+S">
              <Save size={14} /> {t("studio.save")}
            </button>
          </div>
        </div>

        <div className="min-h-0 flex-1">
          <Editor
            height="100%"
            language="python"
            theme={resolved === "light" ? "vs" : "vs-dark"}
            // The loaded file, not `text`: a bound `text` is written back a render late, over newer keys.
            value={source.data?.source}
            onChange={(v) => setText(v ?? "")}
            onMount={onMount}
            options={{
              minimap: { enabled: false },
              fontSize: 13,
              tabSize: 4,
              scrollBeyondLastLine: false,
              quickSuggestions: { other: true, comments: false, strings: true },
              suggestOnTriggerCharacters: true,
              parameterHints: { enabled: true },
              automaticLayout: true,
            }}
          />
        </div>

        <div className="h-64 shrink-0 border-t border-line">
          <div className="flex border-b border-line text-sm">
            {(["problems", "output", "result"] as Tab[]).map((tabId) => (
              <button
                key={tabId}
                className={`px-4 py-1.5 capitalize ${tab === tabId ? "border-b-2 border-accent text-fg" : "text-muted"}`}
                onClick={() => setTab(tabId)}
              >
                {t(TAB_KEY[tabId])}
                {tabId === "problems" && diagnostics.length > 0 && (
                  <span className={`ml-1.5 rounded px-1 text-xs ${errors ? "bg-bad/20 text-bad" : "bg-warn/20 text-warn"}`}>
                    {diagnostics.length}
                  </span>
                )}
              </button>
            ))}
          </div>
          <div className="h-[calc(100%-33px)] overflow-auto p-3 text-sm">
            {tab === "problems" &&
              (diagnostics.length ? (
                diagnostics.map((d, i) => (
                  <button
                    key={i}
                    className="block w-full text-left hover:bg-panel2"
                    onClick={() => {
                      editor.current?.revealLineInCenter(d.line);
                      editor.current?.setPosition({ lineNumber: d.line, column: d.column + 1 });
                      editor.current?.focus();
                    }}
                  >
                    <span className={d.severity === "error" ? "text-bad" : d.severity === "warning" ? "text-warn" : "text-muted"}>
                      {d.severity}
                    </span>{" "}
                    <span className="text-muted">{d.line}:{d.column + 1}</span> {d.message}
                  </button>
                ))
              ) : (
                <div className="text-muted">{t("studio.noProblems")}</div>
              ))}
            {tab === "output" && (
              <div className="space-y-2 font-mono text-xs">
                {job.log.map((l, i) => <div key={i}>{l}</div>)}
                {job.error && <pre className="whitespace-pre-wrap text-bad">{job.error.kind}: {job.error.message}</pre>}
                {check.result && (
                  <div className={check.result.causal ? "text-good" : "text-bad"}>
                    {String(check.result.message)} ({t("studio.rowsChecked", { n: String(check.result.rows_checked) })})
                  </div>
                )}
                {check.error && <pre className="whitespace-pre-wrap text-bad">{check.error.message}</pre>}
                {!job.log.length && !job.error && !check.result && <div className="text-muted">{t("studio.nothingYet")}</div>}
              </div>
            )}
            {tab === "result" &&
              (compare.result ? (
                <CompareTable result={compare.result} />
              ) : run.data ? (
                <div className="space-y-3">
                  <ReusedNotice view={job} />
                  <div className="flex items-center justify-between">
                    <span className="text-muted">{t("studio.runLine", { id: run.data.id, ms: run.data.duration_ms ?? "–" })}</span>
                    <Link className="text-accent" to={`/runs/${run.data.id}`}>{t("studio.openRun")}</Link>
                  </div>
                  <MetricsGrid metrics={run.data.metrics} />
                  <Chart lines={lines} height={200} />
                  <Chart lines={drawdown} height={140} />
                </div>
              ) : (
                <div className="text-muted">{t("studio.runToSee")}</div>
              ))}
          </div>
        </div>
      </div>

      <aside className="w-full shrink-0 space-y-4 border-t border-line bg-panel p-4 md:w-72 md:overflow-auto md:border-l md:border-t-0">
        <div>
          <div className="mb-1 text-xs font-medium uppercase text-muted">{t("studio.data")}</div>
          {datasets.data?.length || recipe ? (
            <>
              <select className="input" aria-label={t("shared.dataset")} value={dataset} onChange={(e) => setDataset(e.target.value)}>
                {recipe && <option value="">{t("studio.ownData")}</option>}
                {(datasets.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.id}</option>)}
              </select>
              {recipe && !dataset && <p className="mt-1.5 text-xs text-muted">{rich(t("studio.recipeNote", { recipe: recipeLine(recipe) }))}</p>}
            </>
          ) : (
            <button
              className="btn w-full justify-center"
              onClick={async () => {
                await makeSample();
                await qc.invalidateQueries({ queryKey: ["datasets"] });
              }}
            >
              {t("studio.loadSample")}
            </button>
          )}
          <select className="input mt-2" value={profile} onChange={(e) => { setProfile(e.target.value); setCash(""); }}>
            {(profiles.data ?? []).filter((p) => p.valid).map((p) => <option key={p.id}>{p.id}</option>)}
          </select>
          <label className="mt-2 block text-xs text-muted">{t("studio.capital")}{currency ? ` (${currency})` : ""}
            <input className="input mt-1" inputMode="decimal" aria-label={t("studio.capital")} value={capital} onChange={(e) => setCash(e.target.value.replace(/[^0-9.]/g, ""))} />
          </label>
        </div>
        <div>
          <div className="mb-1 text-xs font-medium uppercase text-muted">{t("studio.parameters")}</div>
          <ParamForm params={spec?.params ?? []} values={params} onChange={setParams} />
        </div>
        <RiskPanel value={risk} onChange={setRisk} />
        <div className="space-y-2">
          <RerunToggle checked={rerun} onChange={setRerun} disabled={job.state === "queued" || job.state === "running"} />
          <button className="btn btn-primary w-full justify-center" onClick={() => void start()} disabled={!canRun || errors > 0} title="Ctrl+Enter">
            <Play size={14} /> {t("studio.runBacktest")}
          </button>
          <button className="btn w-full justify-center" onClick={() => void startCheck()} disabled={!canRun}>
            <ShieldCheck size={14} /> {t("studio.checkCausality")}
          </button>
          <button className="btn w-full justify-center" onClick={startCompareRun} disabled={!canRun || Object.keys(riskBody(risk)).length === 0} title={t("studio.compareTitle")}>
            {t("studio.compareRisk")}
          </button>
          <JobProgress view={job} onCancel={() => void cancel()} />
          <ReusedNotice view={job} link={(id) => `/runs/${id}`} />
        </div>
      </aside>
    </div>
  );
}

function AlphaPicker({ onPick }: { onPick: (name: string) => void }) {
  const { t } = useI18n();
  const alphas = useAlphas();
  const first = useQuery({ queryKey: ["first"], queryFn: async () => alphas.data?.[0]?.name ?? null, enabled: !!alphas.data });
  useEffect(() => {
    if (first.data) onPick(first.data);
  }, [first.data, onPick]);
  return <div className="p-5 text-muted">{t("studio.pick")}</div>;
}

const COMPARE_KEYS = ["total_return", "cagr", "sharpe_ratio", "max_drawdown", "trades"];
const PERCENT = new Set(["total_return", "cagr", "max_drawdown"]);

function CompareTable({ result }: { result: Record<string, unknown> }) {
  const { t } = useI18n();
  const variants = (result.variants ?? {}) as Record<string, { metrics: Record<string, number | null>; events: { type: string }[] }>;
  const names = Object.keys(variants);
  const show = (key: string, v: number | null | undefined) =>
    v === null || v === undefined ? "–" : PERCENT.has(key) ? `${(v * 100).toFixed(2)}%` : Number(v).toLocaleString(undefined, { maximumFractionDigits: 3 });
  return (
    <div className="space-y-2">
      <div className="text-muted">{t("studio.compareAbout", { benchmark: String(result.benchmark) })}</div>
      <table className="grid">
        <thead><tr><th>{t("studio.metric")}</th>{names.map((n) => <th key={n}>{n}</th>)}</tr></thead>
        <tbody>
          {COMPARE_KEYS.map((k) => (
            <tr key={k}><td>{k}</td>{names.map((n) => <td key={n}>{show(k, variants[n]!.metrics[k])}</td>)}</tr>
          ))}
          <tr><td>{t("studio.riskEvents")}</td>{names.map((n) => <td key={n}>{variants[n]!.events.length}</td>)}</tr>
        </tbody>
      </table>
    </div>
  );
}
