import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, RefreshCw, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, errorText, unwrap } from "../api/client";
import { useDatasets } from "../api/hooks";
import { Candles } from "../components/Candles";
import { DataTable, fmt } from "../components/DataTable";
import { Page } from "../components/Layout";
import { LiveButton, LiveTab } from "../components/Live";

type Tab = "data" | "stats" | "chart" | "merge" | "live";
const OPS = ["eq", "ne", "gt", "ge", "lt", "le", "in", "not_in", "between", "contains", "starts_with", "is_null", "not_null"];

interface Filter { column: string; op: string; value: string }

export function DatasetView() {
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
    queryFn: () => unwrap(api.GET("/api/v1/datasets/{dataset_id}/meta", { params: { path: { dataset_id: id } } })) as Promise<Record<string, unknown>>,
  });

  const refresh = async () => {
    try {
      await unwrap(api.POST("/api/v1/datasets/{dataset_id}/refresh", { params: { path: { dataset_id: id } } }));
      setNotice("Refresh started; follow it in the Jobs list.");
    } catch (e) {
      setNotice(errorText(e));
    }
  };

  if (datasets.isLoading) return <Page title={id}>Loading…</Page>;
  if (!info) return <Page title={id}>Dataset not found. <Link className="text-accent" to="/datasets">Back to datasets</Link></Page>;

  return (
    <Page
      title={id}
      actions={
        <>
          {info.refreshable && <LiveButton id={id} onError={setNotice} />}
          {info.refreshable && <button className="btn" onClick={() => void refresh()}><RefreshCw size={14} /> Refresh</button>}
          <button className="btn" onClick={() => nav("/datasets")}>All datasets</button>
        </>
      }
    >
      <div className="mb-4 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
        <span>{info.rows?.toLocaleString()} rows</span>
        <span>{info.symbols.length} symbols</span>
        <span>{info.interval}</span>
        <span>{info.start?.slice(0, 10)} → {info.end?.slice(0, 10)}</span>
        {info.source && <span>source: {info.source}{info.market ? ` / ${info.market}` : ""}</span>}
        {Boolean(meta.data?.updated) && <span>updated {String(meta.data?.updated).slice(0, 16)}</span>}
        {notice && <span className="text-accent">{notice}</span>}
      </div>
      <div className="mb-4 flex border-b border-line text-sm">
        {((info.refreshable ? ["data", "stats", "chart", "merge", "live"] : ["data", "stats", "chart", "merge"]) as Tab[]).map((t) => (
          <button key={t} className={`px-4 py-1.5 capitalize ${tab === t ? "border-b-2 border-accent text-fg" : "text-muted"}`} onClick={() => setTab(t)}>{t}</button>
        ))}
      </div>
      {tab === "data" && <DataTab id={id} symbols={info.symbols} />}
      {tab === "stats" && <StatsTab id={id} />}
      {tab === "chart" && <ChartTab id={id} symbols={info.symbols} />}
      {tab === "live" && <LiveTab id={id} />}
      {tab === "merge" && <MergeTab id={id} others={(datasets.data ?? []).filter((d) => d.id !== id && d.valid).map((d) => d.id)} onSaved={() => void qc.invalidateQueries({ queryKey: ["datasets"] })} />}
    </Page>
  );
}

// ---- Data -------------------------------------------------------------------------------------

function filterBody(f: Filter) {
  const value = f.op === "in" || f.op === "not_in" ? f.value.split(",").map((s) => s.trim()).filter(Boolean) : f.op === "between" ? f.value.split(",").map((s) => s.trim()) : f.value;
  return { column: f.column, op: f.op, value: f.op === "is_null" || f.op === "not_null" ? null : value };
}

function DataTab({ id, symbols }: { id: string; symbols: string[] }) {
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
      unwrap(
        api.POST("/api/v1/datasets/{dataset_id}/query", {
          params: { path: { dataset_id: id } },
          body: {
            symbols: applied.picked.length ? applied.picked : null,
            start: applied.from || null,
            end: applied.to || null,
            filters: applied.filters.filter((f) => f.column).map(filterBody),
            sort: applied.sort || null,
            descending: applied.desc,
            columns: applied.shown.length ? applied.shown : null,
            offset,
            limit,
          },
        }),
      ),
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
            <summary className="btn cursor-pointer list-none">Symbols {picked.length ? `(${picked.length})` : "(all)"}</summary>
            <div className="absolute z-10 mt-1 max-h-64 w-56 overflow-auto rounded-md border border-line bg-panel p-2 shadow-lg">
              {symbols.map((s) => (
                <label key={s} className="flex items-center gap-2 py-0.5 text-sm"><input type="checkbox" checked={picked.includes(s)} onChange={() => setPicked(picked.includes(s) ? picked.filter((x) => x !== s) : [...picked, s])} />{s}</label>
              ))}
            </div>
          </details>
          <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">From</span><input className="input w-40" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">To</span><input className="input w-40" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
          <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">Sort by</span>
            <select className="input w-36" value={sort} onChange={(e) => setSort(e.target.value)}><option value="">symbol, time</option>{allColumns.map((c) => <option key={c}>{c}</option>)}</select>
          </label>
          <label className="flex items-center gap-1 pb-1.5 text-sm"><input type="checkbox" checked={desc} onChange={(e) => setDesc(e.target.checked)} /> descending</label>
          <details className="relative">
            <summary className="btn cursor-pointer list-none">Columns {shown.length ? `(${shown.length})` : "(all)"}</summary>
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
              <select className="input w-36" value={f.column} onChange={(e) => setFilter(i, { column: e.target.value })}><option value="">column…</option>{allColumns.map((c) => <option key={c}>{c}</option>)}</select>
              <select className="input w-36" value={f.op} onChange={(e) => setFilter(i, { op: e.target.value })}>{OPS.map((o) => <option key={o}>{o}</option>)}</select>
              {f.op !== "is_null" && f.op !== "not_null" && (
                <input className="input w-56" placeholder={f.op === "between" ? "low, high" : f.op.includes("in") ? "a, b, c" : "value"} value={f.value} onChange={(e) => setFilter(i, { value: e.target.value })} />
              )}
              <button className="text-muted hover:text-bad" onClick={() => setFilters(filters.filter((_, k) => k !== i))} aria-label="remove filter"><X size={14} /></button>
            </div>
          ))}
        </div>
        <div className="flex gap-2">
          <button className="btn" onClick={() => setFilters([...filters, { column: "", op: "gt", value: "" }])}><Plus size={14} /> Add filter</button>
          <button className="btn btn-primary" onClick={apply}>Apply</button>
          <button className="btn" onClick={() => { setPicked([]); setFrom(""); setTo(""); setFilters([]); setSort(""); setDesc(false); setShown([]); setOffset(0); setApplied({ picked: [], from: "", to: "", filters: [], sort: "", desc: false, shown: [] }); }}>Reset</button>
        </div>
      </div>
      {result.error && <pre className="whitespace-pre-wrap text-sm text-bad">{errorText(result.error)}</pre>}
      {result.data && (
        <div className="card overflow-hidden">
          <DataTable columns={result.data.columns} rows={result.data.rows} max="32rem" />
          <div className="flex items-center justify-between border-t border-line px-3 py-2 text-sm text-muted">
            <span>{total.toLocaleString()} rows{total ? ` · showing ${offset + 1}–${Math.min(total, offset + limit)}` : ""}</span>
            <span className="flex items-center gap-2">
              <select className="input w-24" value={limit} onChange={(e) => { setLimit(Number(e.target.value)); setOffset(0); }}>{[25, 50, 100, 500].map((n) => <option key={n} value={n}>{n} / page</option>)}</select>
              <button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>Prev</button>
              <button className="btn" disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>Next</button>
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
  const stats = useQuery({
    queryKey: ["stats", id],
    queryFn: () => unwrap(api.GET("/api/v1/datasets/{dataset_id}/stats", { params: { path: { dataset_id: id } } })) as Promise<Record<string, unknown>>,
  });
  const [sortKey, setSortKey] = useState("symbol");
  const [asc, setAsc] = useState(true);
  const per = (stats.data?.per_symbol as Row[] | undefined) ?? [];
  const sorted = useMemo(() => [...per].sort((a, b) => {
    const x = a[sortKey] as number | string, y = b[sortKey] as number | string;
    return (x < y ? -1 : x > y ? 1 : 0) * (asc ? 1 : -1);
  }), [per, sortKey, asc]);
  if (stats.isLoading) return <div className="text-muted">Computing…</div>;
  if (stats.error) return <pre className="text-sm text-bad">{errorText(stats.error)}</pre>;
  const q = stats.data?.quality as Row | null;
  const issues = (q?.issues as string[] | undefined) ?? [];
  const cols: [string, string][] = [["symbol", "Symbol"], ["rows", "Rows"], ["start", "From"], ["end", "To"], ["first_close", "First"], ["last_close", "Last"], ["total_return", "Return"], ["max_drawdown", "Max DD"], ["volatility_per_bar", "Vol/bar"], ["avg_value_traded", "Avg value"], ["gaps", "Gaps"], ["zero_volume_bars", "Zero vol"]];
  const show = (k: string, v: unknown) => (k === "start" || k === "end" ? String(v).slice(0, 10) : k === "total_return" || k === "max_drawdown" || k === "volatility_per_bar" ? (typeof v === "number" ? `${(v * 100).toFixed(2)}%` : "–") : fmt(v));
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[["Rows", fmt(stats.data?.rows)], ["Symbols", fmt(stats.data?.symbols)], ["Interval", String(stats.data?.interval ?? "–")], ["Period", `${String(stats.data?.start ?? "").slice(0, 10)} → ${String(stats.data?.end ?? "").slice(0, 10)}`]].map(([l, v]) => (
          <div key={l} className="card px-3 py-2"><div className="text-xs text-muted">{l}</div><div className="text-lg font-semibold">{v}</div></div>
        ))}
      </div>
      <div className={`card p-3 text-sm ${issues.length ? "border-warn/60" : ""}`}>
        <div className="mb-1 font-medium">Data quality</div>
        {issues.length === 0 ? <div className="text-good">No problems found.</div> : <ul className="list-disc pl-5 text-warn">{issues.map((i) => <li key={i}>{i}</li>)}</ul>}
        {q && <div className="mt-2 text-xs text-muted">{fmt(q.irregular_gaps)} irregular gaps (includes weekends and market breaks) · {fmt(q.zero_volume_bars)} zero-volume bars · {fmt(q.null_cells)} empty cells</div>}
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
        <div className="px-3 py-2 text-xs text-muted">Columns</div>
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
  const [chosen, setChosen] = useState<string[]>([]);
  const [mode, setMode] = useState("union");
  const [how, setHow] = useState("outer");
  const [prefer, setPrefer] = useState("last");
  const [saveAs, setSaveAs] = useState("");
  const body = { datasets: [id, ...chosen], mode, how, prefer, limit: 50 };
  const preview = useMutation({ mutationFn: () => unwrap(api.POST("/api/v1/datasets/merge", { body })) });
  const save = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/datasets/merge", { body: { ...body, save_as: saveAs } })),
    onSuccess: onSaved,
  });
  const out = save.data ?? preview.data;
  const summary = out?.summary as { rows?: number; symbols?: string[]; start?: string; end?: string } | undefined;
  return (
    <div className="space-y-3">
      <div className="card space-y-3 p-4">
        <div className="text-sm">Merge <b>{id}</b> with:</div>
        <div className="flex flex-wrap gap-3">
          {others.length === 0 && <span className="text-sm text-muted">No other datasets yet.</span>}
          {others.map((o) => <label key={o} className="flex items-center gap-1.5 text-sm"><input type="checkbox" checked={chosen.includes(o)} onChange={() => setChosen(chosen.includes(o) ? chosen.filter((x) => x !== o) : [...chosen, o])} />{o}</label>)}
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">Mode</span>
            <select className="input w-72" value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="union">Union: stack rows (same columns)</option>
              <option value="join">Join: add columns on datetime + symbol</option>
            </select>
          </label>
          {mode === "join" && <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">Rows kept</span><select className="input w-32" value={how} onChange={(e) => setHow(e.target.value)}><option value="outer">all (outer)</option><option value="inner">in both (inner)</option><option value="left">first only (left)</option></select></label>}
          {mode === "union" && <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">On a duplicate bar keep</span><select className="input w-32" value={prefer} onChange={(e) => setPrefer(e.target.value)}><option value="last">the later dataset</option><option value="first">the first dataset</option></select></label>}
          <button className="btn btn-primary" disabled={chosen.length === 0 || preview.isPending} onClick={() => preview.mutate()}>Preview</button>
        </div>
        {(preview.error || save.error) && <pre className="whitespace-pre-wrap text-sm text-bad">{errorText(preview.error ?? save.error)}</pre>}
      </div>
      {out && (
        <div className="card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
            <span className="text-muted">{summary?.rows?.toLocaleString()} rows · {summary?.symbols?.length ?? 0} symbols · {summary?.start?.slice(0, 10)} → {summary?.end?.slice(0, 10)}{mode === "union" ? ` · ${out.conflicts} duplicate bars resolved` : ""}</span>
            <span className="flex items-center gap-2">
              <input className="input w-44" placeholder="save as…" value={saveAs} onChange={(e) => setSaveAs(e.target.value)} />
              <button className="btn" disabled={!saveAs || save.isPending} onClick={() => save.mutate()}>Save as dataset</button>
            </span>
          </div>
          {save.data?.saved && <div className="px-3 pb-2 text-sm text-good">Saved <Link className="text-accent" to={`/datasets/${save.data.saved.id}`}>{save.data.saved.id}</Link> ({save.data.saved.rows?.toLocaleString()} rows).</div>}
          <DataTable columns={out.columns} rows={out.rows} max="24rem" />
        </div>
      )}
    </div>
  );
}
