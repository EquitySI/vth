import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, RefreshCw, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { errorText } from "../api/client";
import { datasetMeta, datasetQuery, datasetStats, mergeDatasets, startRefresh } from "../api/commands";
import { useDatasets } from "../api/hooks";
import { Candles } from "../components/Candles";
import { CompareHealth } from "../components/CompareHealth";
import { DataTable, fmt } from "../components/DataTable";
import { Page } from "../components/Layout";
import { LiveButton, LiveTab } from "../components/Live";
import { useI18n, type MessageKey } from "../lib/i18n";
import { COMPOSITE } from "./Datasets";

type Tab = "data" | "stats" | "chart" | "compare" | "merge" | "live";
const TAB_KEY: Record<Tab, MessageKey> = { data: "datasetView.tabData", stats: "datasetView.tabStats", chart: "datasetView.tabChart", compare: "datasetView.tabCompare", merge: "datasetView.tabMerge", live: "datasetView.tabLive" };
const OPS = ["eq", "ne", "gt", "ge", "lt", "le", "in", "not_in", "between", "contains", "starts_with", "is_null", "not_null"];

interface Filter { column: string; op: string; value: string }

interface RecipeLeg { source: string; market: string; scale?: number | null; symbols: string[]; symbol_map?: Record<string, string> }

/** The legs a download recipe records: a renamed single-source recipe is one leg, a plain one has none to show. */
function recipeLegs(recipe: Record<string, unknown> | undefined): RecipeLeg[] {
  if (!recipe) return [];
  if (Array.isArray(recipe.legs)) return recipe.legs as RecipeLeg[];
  const symbolMap = recipe.symbol_map as Record<string, string> | undefined;
  if (!symbolMap || Object.keys(symbolMap).length === 0) return [];
  return [{ ...(recipe as unknown as RecipeLeg), symbol_map: symbolMap }];
}

export function DatasetView() {
  const { t } = useI18n();
  const { id = "" } = useParams();
  const datasets = useDatasets();
  const nav = useNavigate();
  const qc = useQueryClient();
  const info = datasets.data?.find((d) => d.id === id);
  const [tab, setTab] = useState<Tab>("data");
  const [notice, setNotice] = useState("");
  const meta = useQuery({
    queryKey: ["meta", id],
    retry: false,
    queryFn: async () => {
      const recipe = await datasetMeta(id);
      if (!recipe) throw new Error("this dataset was not downloaded");
      return recipe;
    },
  });

  const refresh = async () => {
    try {
      startRefresh(id);
      setNotice(t("datasetView.refreshStarted"));
    } catch (e) {
      setNotice(errorText(e));
    }
  };

  if (datasets.isLoading) return <Page title={id}>{t("shared.loading")}</Page>;
  if (!info) return <Page title={id}>{t("datasetView.notFound")} <Link className="text-accent" to="/datasets">{t("datasetView.backToDatasets")}</Link></Page>;

  const legs = recipeLegs(meta.data);
  const sourceText = info.source === COMPOSITE
    ? (legs.length ? t("datasetView.legsSource", { n: legs.length }) : t("datasets.multiSource"))
    : `${info.source}${info.market ? ` / ${info.market}` : ""}`;

  return (
    <Page
      title={id}
      actions={
        <>
          {info.refreshable && <LiveButton id={id} onError={setNotice} />}
          {info.refreshable && <button className="btn" onClick={() => void refresh()}><RefreshCw size={14} /> {t("shared.refresh")}</button>}
          <button className="btn" onClick={() => nav("/datasets")}>{t("datasetView.allDatasets")}</button>
        </>
      }
    >
      <div className="mb-4 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
        <span>{t("datasetView.rowsCount", { n: info.rows?.toLocaleString() ?? "" })}</span>
        <span>{t("datasetView.symbolsCount", { n: info.symbols.length })}</span>
        <span>{info.interval}</span>
        <span>{info.start?.slice(0, 10)} → {info.end?.slice(0, 10)}</span>
        {info.source && <span>{t("datasetView.source", { source: sourceText })}</span>}
        {Boolean(meta.data?.updated) && <span>{t("datasetView.updated", { time: String(meta.data?.updated).slice(0, 16) })}</span>}
        {notice && <span className="text-accent">{notice}</span>}
      </div>
      {legs.length > 0 && <LegsTable legs={legs} />}
      <div className="mb-4 flex overflow-x-auto whitespace-nowrap border-b border-line text-sm">
        {((info.refreshable ? ["data", "stats", "chart", "compare", "merge", "live"] : ["data", "stats", "chart", "compare", "merge"]) as Tab[]).map((tabId) => (
          <button key={tabId} className={`px-4 py-1.5 capitalize ${tab === tabId ? "border-b-2 border-accent text-fg" : "text-muted"}`} onClick={() => setTab(tabId)}>{t(TAB_KEY[tabId])}</button>
        ))}
      </div>
      {tab === "data" && <DataTab id={id} symbols={info.symbols} />}
      {tab === "stats" && <StatsTab id={id} />}
      {tab === "chart" && <ChartTab id={id} symbols={info.symbols} />}
      {tab === "compare" && <CompareHealth id={id} symbols={info.symbols} />}
      {tab === "live" && <LiveTab id={id} />}
      {tab === "merge" && <MergeTab id={id} others={(datasets.data ?? []).filter((d) => d.id !== id && d.valid).map((d) => d.id)} onSaved={() => void qc.invalidateQueries({ queryKey: ["datasets"] })} />}
    </Page>
  );
}

function LegsTable({ legs }: { legs: RecipeLeg[] }) {
  const { t } = useI18n();
  const title = t("datasetView.legsTitle");
  return (
    <div className="card mb-4 overflow-hidden">
      <div className="px-3 py-2 text-xs text-muted">{title}</div>
      <div className="max-h-64 overflow-auto">
        <table className="grid" aria-label={title}>
          <thead><tr><th>{t("datasetView.legsColSource")}</th><th>{t("datasetView.legsColRaw")}</th><th>{t("datasetView.legsColName")}</th><th>{t("datasetView.legsColScale")}</th></tr></thead>
          <tbody>
            {legs.flatMap((leg) => leg.symbols.map((symbol) => (
              <tr key={`${leg.source}\n${leg.market}\n${symbol}`}>
                <td className="text-muted">{leg.source} / {leg.market}</td>
                <td>{symbol}</td>
                <td className="font-medium">{leg.symbol_map?.[symbol] ?? symbol}</td>
                <td className="text-right tabular-nums">{leg.scale ?? "–"}</td>
              </tr>
            )))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---- Data -------------------------------------------------------------------------------------

function filterBody(f: Filter) {
  const value = f.op === "in" || f.op === "not_in" ? f.value.split(",").map((s) => s.trim()).filter(Boolean) : f.op === "between" ? f.value.split(",").map((s) => s.trim()) : f.value;
  return { column: f.column, op: f.op, value: f.op === "is_null" || f.op === "not_null" ? null : value };
}

function DataTab({ id, symbols }: { id: string; symbols: string[] }) {
  const { t } = useI18n();
  const [picked, setPicked] = useState<string[]>([]);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [filters, setFilters] = useState<Filter[]>([]);
  const [sort, setSort] = useState("");
  const [desc, setDesc] = useState(false);
  const [shown, setShown] = useState<string[]>([]);
  const [offset, setOffset] = useState(0);
  const [limit, setLimit] = useState(50);
  const [applied, setApplied] = useState({ picked, from, to, filters, sort, desc, shown });

  const result = useQuery({
    queryKey: ["query", id, applied, offset, limit],
    placeholderData: (prev) => prev,
    retry: false,
    queryFn: () =>
      datasetQuery(id, {
        symbols: applied.picked.length ? applied.picked : null,
        start: applied.from || null,
        end: applied.to || null,
        filters: applied.filters.filter((f) => f.column).map(filterBody),
        sort: applied.sort || null,
        descending: applied.desc,
        columns: applied.shown.length ? applied.shown : null,
        offset,
        limit,
      }),
  });
  const [allColumns, setAllColumns] = useState<string[]>([]);
  useEffect(() => {
    if (result.data && allColumns.length === 0 && applied.shown.length === 0) setAllColumns(result.data.columns);
  }, [result.data, allColumns.length, applied.shown.length]);

  const apply = () => {
    setOffset(0);
    setApplied({ picked, from, to, filters, sort, desc, shown });
  };
  const setFilter = (i: number, patch: Partial<Filter>) => setFilters(filters.map((f, k) => (k === i ? { ...f, ...patch } : f)));
  const total = result.data?.total ?? 0;

  return (
    <div className="space-y-3">
      <div className="card space-y-3 p-3">
        <div className="flex flex-wrap items-end gap-3">
          <details className="relative">
            <summary className="btn cursor-pointer list-none">{t("datasetView.symbolsSummary", { n: picked.length ? `(${picked.length})` : t("datasetView.all") })}</summary>
            <div className="absolute z-10 mt-1 max-h-64 w-56 overflow-auto rounded-md border border-line bg-panel p-2 shadow-lg">
              {symbols.map((s) => (
                <label key={s} className="flex items-center gap-2 py-0.5 text-sm"><input type="checkbox" checked={picked.includes(s)} onChange={() => setPicked(picked.includes(s) ? picked.filter((x) => x !== s) : [...picked, s])} />{s}</label>
              ))}
            </div>
          </details>
          <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">{t("shared.from")}</span><input className="input w-40" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">{t("shared.to")}</span><input className="input w-40" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
          <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">{t("datasetView.sortBy")}</span>
            <select className="input w-36" value={sort} onChange={(e) => setSort(e.target.value)}><option value="">{t("datasetView.symbolTime")}</option>{allColumns.map((c) => <option key={c}>{c}</option>)}</select>
          </label>
          <label className="flex items-center gap-1 pb-1.5 text-sm"><input type="checkbox" checked={desc} onChange={(e) => setDesc(e.target.checked)} /> {t("datasetView.descending")}</label>
          <details className="relative">
            <summary className="btn cursor-pointer list-none">{t("datasetView.columnsSummary", { n: shown.length ? `(${shown.length})` : t("datasetView.all") })}</summary>
            <div className="absolute z-10 mt-1 max-h-64 w-48 overflow-auto rounded-md border border-line bg-panel p-2 shadow-lg">
              {allColumns.map((c) => (
                <label key={c} className="flex items-center gap-2 py-0.5 text-sm"><input type="checkbox" checked={shown.includes(c)} onChange={() => setShown(shown.includes(c) ? shown.filter((x) => x !== c) : [...shown, c])} />{c}</label>
              ))}
            </div>
          </details>
        </div>
        <div className="space-y-1.5">
          {filters.map((f, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <select className="input w-36" value={f.column} onChange={(e) => setFilter(i, { column: e.target.value })}><option value="">{t("datasetView.columnPlaceholder")}</option>{allColumns.map((c) => <option key={c}>{c}</option>)}</select>
              <select className="input w-36" value={f.op} onChange={(e) => setFilter(i, { op: e.target.value })}>{OPS.map((o) => <option key={o}>{o}</option>)}</select>
              {f.op !== "is_null" && f.op !== "not_null" && (
                <input className="input w-56" placeholder={f.op === "between" ? t("datasetView.phBetween") : f.op.includes("in") ? t("datasetView.phList") : t("shared.value")} value={f.value} onChange={(e) => setFilter(i, { value: e.target.value })} />
              )}
              <button className="text-muted hover:text-bad" onClick={() => setFilters(filters.filter((_, k) => k !== i))} aria-label={t("shared.removeFilter")}><X size={14} /></button>
            </div>
          ))}
        </div>
        <div className="flex gap-2">
          <button className="btn" onClick={() => setFilters([...filters, { column: "", op: "gt", value: "" }])}><Plus size={14} /> {t("shared.addFilter")}</button>
          <button className="btn btn-primary" onClick={apply}>{t("shared.apply")}</button>
          <button className="btn" onClick={() => { setPicked([]); setFrom(""); setTo(""); setFilters([]); setSort(""); setDesc(false); setShown([]); setOffset(0); setApplied({ picked: [], from: "", to: "", filters: [], sort: "", desc: false, shown: [] }); }}>{t("shared.reset")}</button>
        </div>
      </div>
      {result.error && <pre className="whitespace-pre-wrap text-sm text-bad">{errorText(result.error)}</pre>}
      {result.data && (
        <div className="card overflow-hidden">
          <DataTable columns={result.data.columns} rows={result.data.rows} max="32rem" />
          <div className="flex items-center justify-between border-t border-line px-3 py-2 text-sm text-muted">
            <span>{t("datasetView.rowsCount", { n: total.toLocaleString() })}{total ? ` · ${t("datasetView.showing", { from: offset + 1, to: Math.min(total, offset + limit) })}` : ""}</span>
            <span className="flex items-center gap-2">
              <select className="input w-24" value={limit} onChange={(e) => { setLimit(Number(e.target.value)); setOffset(0); }}>{[25, 50, 100, 500].map((n) => <option key={n} value={n}>{t("datasetView.perPage", { n })}</option>)}</select>
              <button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>{t("shared.prev")}</button>
              <button className="btn" disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>{t("shared.next")}</button>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

// ---- Stats ------------------------------------------------------------------------------------

type Row = Record<string, unknown>;

function StatsTab({ id }: { id: string }) {
  const { t } = useI18n();
  const stats = useQuery({
    queryKey: ["stats", id],
    queryFn: () => datasetStats(id),
  });
  const [sortKey, setSortKey] = useState("symbol");
  const [asc, setAsc] = useState(true);
  const per = (stats.data?.per_symbol as Row[] | undefined) ?? [];
  const sorted = useMemo(() => [...per].sort((a, b) => {
    const x = a[sortKey] as number | string, y = b[sortKey] as number | string;
    return (x < y ? -1 : x > y ? 1 : 0) * (asc ? 1 : -1);
  }), [per, sortKey, asc]);
  if (stats.isLoading) return <div className="text-muted">{t("datasetView.computing")}</div>;
  if (stats.error) return <pre className="text-sm text-bad">{errorText(stats.error)}</pre>;
  const q = stats.data?.quality as Row | null;
  const issues = (q?.issues as string[] | undefined) ?? [];
  const cols: [string, string][] = [["symbol", t("datasetView.colSymbol")], ["rows", t("shared.rows")], ["start", t("shared.from")], ["end", t("shared.to")], ["first_close", t("datasetView.colFirst")], ["last_close", t("datasetView.colLast")], ["total_return", t("shared.return")], ["max_drawdown", t("shared.maxDd")], ["volatility_per_bar", t("datasetView.colVolBar")], ["avg_value_traded", t("datasetView.colAvgValue")], ["gaps", t("datasetView.colGaps")], ["zero_volume_bars", t("datasetView.colZeroVol")]];
  const show = (k: string, v: unknown) => (k === "start" || k === "end" ? String(v).slice(0, 10) : k === "total_return" || k === "max_drawdown" || k === "volatility_per_bar" ? (typeof v === "number" ? `${(v * 100).toFixed(2)}%` : "–") : fmt(v));
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[[t("shared.rows"), fmt(stats.data?.rows)], [t("shared.symbols"), fmt(stats.data?.symbols)], [t("shared.interval"), String(stats.data?.interval ?? "–")], [t("shared.period"), `${String(stats.data?.start ?? "").slice(0, 10)} → ${String(stats.data?.end ?? "").slice(0, 10)}`]].map(([l, v]) => (
          <div key={l} className="card px-3 py-2"><div className="text-xs text-muted">{l}</div><div className="text-lg font-semibold">{v}</div></div>
        ))}
      </div>
      <div className={`card p-3 text-sm ${issues.length ? "border-warn/60" : ""}`}>
        <div className="mb-1 font-medium">{t("datasetView.quality")}</div>
        {issues.length === 0 ? <div className="text-good">{t("datasetView.noProblems")}</div> : <ul className="list-disc pl-5 text-warn">{issues.map((i) => <li key={i}>{i}</li>)}</ul>}
        {q && <div className="mt-2 text-xs text-muted">{t("datasetView.qualityLine", { gaps: fmt(q.irregular_gaps), zero: fmt(q.zero_volume_bars), empty: fmt(q.null_cells) })}</div>}
      </div>
      {per.length > 0 && (
        <div className="card overflow-hidden">
          <div className="overflow-auto" style={{ maxHeight: "28rem" }}>
            <table className="grid">
              <thead><tr>{cols.map(([k, l]) => <th key={k} className="cursor-pointer select-none" onClick={() => { if (sortKey === k) setAsc(!asc); else { setSortKey(k); setAsc(true); } }}>{l}{sortKey === k ? (asc ? " ↑" : " ↓") : ""}</th>)}</tr></thead>
              <tbody>{sorted.map((r) => <tr key={String(r.symbol)}>{cols.map(([k]) => <td key={k} className={typeof r[k] === "number" ? "text-right tabular-nums" : ""}>{show(k, r[k])}</td>)}</tr>)}</tbody>
            </table>
          </div>
        </div>
      )}
      <div className="card overflow-hidden">
        <div className="px-3 py-2 text-xs text-muted">{t("datasetView.columns")}</div>
        <DataTable columns={["name", "dtype", "nulls", "min", "p25", "median", "p75", "max", "mean", "std"]} rows={((stats.data?.columns as Row[]) ?? []).map((c) => ["name", "dtype", "nulls", "min", "p25", "median", "p75", "max", "mean", "std"].map((k) => (k === "min" || k === "max") && typeof c[k] === "string" ? String(c[k]).slice(0, 10) : c[k]))} />
      </div>
    </div>
  );
}

// ---- Chart ------------------------------------------------------------------------------------

function ChartTab({ id, symbols }: { id: string; symbols: string[] }) {
  const [symbol, setSymbol] = useState(symbols[0] ?? "");
  if (!symbol) return null;
  return (
    <div className="card p-3">
      <select className="input mb-2 w-48" value={symbol} onChange={(e) => setSymbol(e.target.value)}>{symbols.map((s) => <option key={s}>{s}</option>)}</select>
      <Candles dataset={id} symbol={symbol} height={420} />
    </div>
  );
}

// ---- Merge ------------------------------------------------------------------------------------

function MergeTab({ id, others, onSaved }: { id: string; others: string[]; onSaved: () => void }) {
  const { t } = useI18n();
  const [chosen, setChosen] = useState<string[]>([]);
  const [mode, setMode] = useState("union");
  const [how, setHow] = useState("outer");
  const [prefer, setPrefer] = useState("last");
  const [saveAs, setSaveAs] = useState("");
  const body = { datasets: [id, ...chosen], mode, how, prefer, limit: 50 };
  const preview = useMutation({ mutationFn: () => mergeDatasets(body) });
  const save = useMutation({
    mutationFn: () => mergeDatasets({ ...body, save_as: saveAs }),
    onSuccess: onSaved,
  });
  const out = save.data ?? preview.data;
  const summary = out?.summary as { rows?: number; symbols?: string[]; start?: string; end?: string } | undefined;
  return (
    <div className="space-y-3">
      <div className="card space-y-3 p-4">
        <div className="text-sm">{t("datasetView.mergeBefore")} <b>{id}</b> {t("datasetView.mergeAfter")}</div>
        <div className="flex flex-wrap gap-3">
          {others.length === 0 && <span className="text-sm text-muted">{t("datasetView.noOthers")}</span>}
          {others.map((o) => <label key={o} className="flex items-center gap-1.5 text-sm"><input type="checkbox" checked={chosen.includes(o)} onChange={() => setChosen(chosen.includes(o) ? chosen.filter((x) => x !== o) : [...chosen, o])} />{o}</label>)}
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">{t("datasetView.mode")}</span>
            <select className="input w-72" value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="union">{t("datasetView.union")}</option>
              <option value="join">{t("datasetView.join")}</option>
            </select>
          </label>
          {mode === "join" && <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">{t("datasetView.rowsKept")}</span><select className="input w-32" value={how} onChange={(e) => setHow(e.target.value)}><option value="outer">{t("datasetView.outer")}</option><option value="inner">{t("datasetView.inner")}</option><option value="left">{t("datasetView.left")}</option></select></label>}
          {mode === "union" && <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">{t("datasetView.onDuplicate")}</span><select className="input w-32" value={prefer} onChange={(e) => setPrefer(e.target.value)}><option value="last">{t("datasetView.later")}</option><option value="first">{t("datasetView.first")}</option></select></label>}
          <button className="btn btn-primary" disabled={chosen.length === 0 || preview.isPending} onClick={() => preview.mutate()}>{t("shared.preview")}</button>
        </div>
        {(preview.error || save.error) && <pre className="whitespace-pre-wrap text-sm text-bad">{errorText(preview.error ?? save.error)}</pre>}
      </div>
      {out && (
        <div className="card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
            <span className="text-muted">{t("download.resultLine", { rows: summary?.rows?.toLocaleString() ?? "", symbols: summary?.symbols?.length ?? 0, start: summary?.start?.slice(0, 10) ?? "", end: summary?.end?.slice(0, 10) ?? "" })}{mode === "union" ? ` · ${t("datasetView.duplicatesResolved", { n: out.conflicts })}` : ""}</span>
            <span className="flex items-center gap-2">
              <input className="input w-44" placeholder={t("shared.saveAs")} value={saveAs} onChange={(e) => setSaveAs(e.target.value)} />
              <button className="btn" disabled={!saveAs || save.isPending} onClick={() => save.mutate()}>{t("shared.saveAsDataset")}</button>
            </span>
          </div>
          {save.data?.saved && <div className="px-3 pb-2 text-sm text-good">{t("datasetView.savedBefore")} <Link className="text-accent" to={`/datasets/${save.data.saved.id}`}>{save.data.saved.id}</Link> {t("datasetView.savedAfter", { n: save.data.saved.rows?.toLocaleString() ?? "" })}</div>}
          <DataTable columns={out.columns} rows={out.rows} max="24rem" />
        </div>
      )}
    </div>
  );
}
