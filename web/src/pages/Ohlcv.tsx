import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, RefreshCw, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText, unwrap, type Schemas } from "../api/client";
import { Candles } from "../components/Candles";
import { DataTable } from "../components/DataTable";
import { Page } from "../components/Layout";
import { Badge, Modal, Tabs } from "../components/ui";
import { day } from "../lib/format";

type Series = Schemas["OhlcvSeries"];
interface Filter { column: string; op: string; value: string }

const COLUMNS = ["datetime", "source", "market", "symbol", "instrument", "interval", "open", "high", "low", "close", "volume", "scale"];
const OPS = ["eq", "ne", "gt", "ge", "lt", "le", "in", "not_in", "between", "contains", "starts_with"];
const TABS = ["bars", "chart", "panel"] as const;

const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

function Chips({ label, items, picked, onToggle }: { label: string; items: { value: string; instruments: number; rows: number }[]; picked: string[]; onToggle: (v: string) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="w-16 text-xs text-muted">{label}</span>
      {items.map((m) => (
        <button
          key={m.value}
          onClick={() => onToggle(m.value)}
          className={`rounded-full border px-2.5 py-0.5 text-xs ${picked.includes(m.value) ? "border-accent bg-accent/15 text-accent" : "border-line text-muted hover:text-fg"}`}
          title={`${m.rows.toLocaleString()} bars`}
        >
          {m.value} <span className="opacity-60">{m.instruments}</span>
        </button>
      ))}
    </div>
  );
}

export function Ohlcv() {
  const qc = useQueryClient();
  const catalog = useQuery({ queryKey: ["ohlcv-catalog"], queryFn: () => unwrap(api.GET("/api/v1/ohlcv/catalog")) });
  const [markets, setMarkets] = useState<string[]>([]);
  const [sources, setSources] = useState<string[]>([]);
  const [interval, setInterval_] = useState("1d");
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [filters, setFilters] = useState<Filter[]>([]);
  const [tab, setTab] = useState<(typeof TABS)[number]>("bars");
  const [offset, setOffset] = useState(0);
  const [note, setNote] = useState("");
  const [detail, setDetail] = useState<Series | null>(null);

  const shown = useMemo(
    () =>
      (catalog.data?.series ?? []).filter(
        (s) =>
          s.interval === interval &&
          (markets.length === 0 || markets.includes(s.market)) &&
          (sources.length === 0 || sources.includes(s.source)) &&
          (!search || s.instrument.includes(search.toUpperCase())),
      ),
    [catalog.data, interval, markets, sources, search],
  );
  const chosen = picked.filter((p) => shown.some((s) => s.instrument === p));
  const selection = {
    instruments: chosen.length ? chosen : null,
    markets: markets.length ? markets : null,
    sources: sources.length ? sources : null,
    interval,
    filters: filters.filter((f) => f.column).map((f) => ({ column: f.column, op: f.op, value: f.op === "in" || f.op === "not_in" ? f.value.split(",").map((v) => v.trim()) : f.op === "between" ? f.value.split(",").map((v) => v.trim()) : f.value })),
  };
  const key = JSON.stringify([selection, offset]);
  const rows = useQuery({
    queryKey: ["ohlcv-query", key],
    enabled: tab === "bars" && !!catalog.data?.rows,
    queryFn: () => unwrap(api.POST("/api/v1/ohlcv/query", { body: { ...selection, sort: "datetime", descending: true, offset, limit: 100 } })),
  });
  const total = rows.data?.total ?? 0;
  const first = chosen[0] ?? shown[0]?.instrument;

  const sync = async () => {
    try {
      const r = await unwrap(api.POST("/api/v1/ohlcv/sync"));
      setNote(`Synced ${r.datasets.length} datasets, ${r.rows_added.toLocaleString()} bars added.`);
      await qc.invalidateQueries({ queryKey: ["ohlcv-catalog"] });
    } catch (e) {
      setNote(errorText(e));
    }
  };

  return (
    <Page
      title="OHLCV store"
      actions={
        <>
          <Link className="btn" to="/datasets/download">Download data</Link>
          <button className="btn" onClick={() => void sync()} title="Put every downloaded dataset into the store"><RefreshCw size={14} /> Sync datasets</button>
        </>
      }
    >
      <p className="mb-3 text-sm text-muted">
        Every downloaded bar of every market in one table. Filter it by market, symbol, interval or any column, tick the
        instruments you want, and save them as one aligned panel an alpha can trade.
        {catalog.data && <> <b className="text-fg">{catalog.data.rows.toLocaleString()}</b> bars in <b className="text-fg">{catalog.data.series.length}</b> series.</>}
        {note && <span className="ml-2 text-accent">{note}</span>}
      </p>
      <div className="card mb-3 space-y-2 p-3">
        <Chips label="Market" items={catalog.data?.markets ?? []} picked={markets} onToggle={(v) => setMarkets(toggle(markets, v))} />
        <Chips label="Source" items={catalog.data?.sources ?? []} picked={sources} onToggle={(v) => setSources(toggle(sources, v))} />
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm"><span className="w-16 text-xs text-muted">Interval</span>
            <select className="input w-24" value={interval} onChange={(e) => { setInterval_(e.target.value); setPicked([]); setOffset(0); }}>
              {(catalog.data?.intervals ?? []).map((i) => <option key={i.value}>{i.value}</option>)}
            </select>
          </label>
          <input className="input w-56" placeholder="Search symbol…" value={search} onChange={(e) => setSearch(e.target.value)} />
          <button className="btn" onClick={() => setFilters([...filters, { column: "close", op: "gt", value: "" }])}><Plus size={14} /> Add filter</button>
        </div>
        {filters.map((f, i) => (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <select className="input w-36" value={f.column} onChange={(e) => setFilters(filters.map((x, k) => (k === i ? { ...x, column: e.target.value } : x)))}>{COLUMNS.map((c) => <option key={c}>{c}</option>)}</select>
            <select className="input w-32" value={f.op} onChange={(e) => setFilters(filters.map((x, k) => (k === i ? { ...x, op: e.target.value } : x)))}>{OPS.map((o) => <option key={o}>{o}</option>)}</select>
            <input className="input w-56" placeholder="value" value={f.value} onChange={(e) => setFilters(filters.map((x, k) => (k === i ? { ...x, value: e.target.value } : x)))} />
            <button className="text-muted hover:text-bad" aria-label="remove filter" onClick={() => setFilters(filters.filter((_, k) => k !== i))}><X size={14} /></button>
          </div>
        ))}
      </div>

      <div className="card mb-3 overflow-hidden">
        <div className="flex items-center justify-between border-b border-line px-3 py-1.5 text-xs text-muted">
          <span>{shown.length} series at {interval}; {chosen.length ? `${chosen.length} ticked` : "none ticked: all shown are used"}</span>
          <span className="flex gap-3">
            <button className="hover:text-accent" onClick={() => setPicked(shown.map((s) => s.instrument))}>Tick all shown</button>
            <button className="hover:text-accent" onClick={() => setPicked([])}>Clear</button>
          </span>
        </div>
        <div className="max-h-72 overflow-auto">
          <table className="grid">
            <thead><tr><th /><th>Instrument</th><th>Symbol</th><th>Market</th><th>Source</th><th>Bars</th><th>Period</th><th>Last close</th></tr></thead>
            <tbody>
              {shown.map((s: Series) => (
                <tr key={s.instrument + s.market} className="cursor-pointer hover:bg-panel2" onClick={() => setPicked(toggle(picked, s.instrument))}>
                  <td><input type="checkbox" aria-label={s.instrument} checked={picked.includes(s.instrument)} onChange={() => setPicked(toggle(picked, s.instrument))} onClick={(e) => e.stopPropagation()} /></td>
                  <td><button className="font-medium hover:text-accent" title="Open the instrument" onClick={(e) => { e.stopPropagation(); setDetail(s); }}>{s.instrument}</button></td>
                  <td className="text-muted">{s.symbol}</td>
                  <td>{s.market}</td>
                  <td className="text-muted">{s.source}</td>
                  <td className="tabular-nums">{s.rows.toLocaleString()}</td>
                  <td className="text-muted">{s.first.slice(0, 10)} → {s.last.slice(0, 10)}</td>
                  <td className="text-right tabular-nums">{s.last_close?.toLocaleString("en-US", { maximumFractionDigits: 2 })}</td>
                </tr>
              ))}
              {shown.length === 0 && <tr><td colSpan={8} className="text-muted">Nothing matches. {catalog.data?.rows === 0 && <>The store is empty: <Link className="text-accent" to="/datasets/download">download data</Link>.</>}</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      <div><Tabs<(typeof TABS)[number]> value={tab} onChange={setTab} options={[{ id: "bars", label: "Bars" }, { id: "chart", label: "Chart" }, { id: "panel", label: "Panel for backtests" }]} /></div>

      {tab === "bars" && (
        <div className="card p-3">
          {rows.error && <pre className="whitespace-pre-wrap text-sm text-bad">{errorText(rows.error)}</pre>}
          {rows.data && <DataTable columns={rows.data.columns} rows={rows.data.rows} max="26rem" />}
          <div className="mt-2 flex items-center gap-3 text-xs text-muted">
            <span>{total.toLocaleString()} rows, newest first</span>
            <button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 100))}>Prev</button>
            <button className="btn" disabled={offset + 100 >= total} onClick={() => setOffset(offset + 100)}>Next</button>
          </div>
        </div>
      )}
      {tab === "chart" && (
        <div className="card p-3">
          {first ? <><div className="mb-2 text-sm text-muted">{first} · {interval}{chosen.length > 1 ? " (first ticked)" : ""}</div><Candles symbol={first} interval={interval} height={380} /></> : <span className="text-muted">Tick an instrument.</span>}
        </div>
      )}
      {tab === "panel" && <PanelBuilder instruments={chosen.length ? chosen : shown.map((s) => s.instrument)} interval={interval} />}
      {detail && <InstrumentDialog s={detail} picked={picked.includes(detail.instrument)} onTick={() => setPicked(toggle(picked, detail.instrument))} onClose={() => setDetail(null)} />}
    </Page>
  );
}

function InstrumentDialog({ s, picked, onTick, onClose }: { s: Series; picked: boolean; onTick: () => void; onClose: () => void }) {
  const recent = useQuery({
    queryKey: ["ohlcv-recent", s.instrument, s.interval],
    queryFn: () => unwrap(api.POST("/api/v1/ohlcv/query", { body: { instruments: [s.instrument], interval: s.interval, columns: ["datetime", "open", "high", "low", "close", "volume"], sort: "datetime", descending: true, limit: 12 } })),
  });
  return (
    <Modal
      width={980}
      onClose={onClose}
      title={<span className="flex flex-wrap items-center gap-2">{s.instrument}<Badge kind="accent">{s.market}</Badge><Badge>{s.source}</Badge><Badge>{s.interval}</Badge></span>}
      footer={<><button className={`btn ${picked ? "" : "btn-primary"}`} onClick={onTick}>{picked ? "Untick for the panel" : "Tick for the panel"}</button><button className="btn" onClick={onClose}>Close</button></>}
    >
      <div className="mb-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <div className="stat"><div className="k">Bars</div><div className="v">{s.rows.toLocaleString()}</div></div>
        <div className="stat"><div className="k">Last close</div><div className="v">{s.last_close?.toLocaleString("en-US", { maximumFractionDigits: 4 })}</div></div>
        <div className="stat"><div className="k">Period</div><div className="v whitespace-nowrap text-sm">{day(s.first)} → {day(s.last)}</div></div>
        <div className="stat"><div className="k">Scale</div><div className="v">{s.scale ?? 1}</div></div>
      </div>
      <div className="card mb-3 p-3"><Candles symbol={s.instrument} interval={s.interval} height={320} /></div>
      {recent.data && <div className="card overflow-x-auto"><DataTable columns={recent.data.columns} rows={recent.data.rows} max="16rem" /></div>}
    </Modal>
  );
}

function PanelBuilder({ instruments, interval }: { instruments: string[]; interval: string }) {
  const qc = useQueryClient();
  const [clock, setClock] = useState("");
  const [tolerance, setTolerance] = useState("");
  const [saveAs, setSaveAs] = useState("");
  const [result, setResult] = useState<Schemas["OhlcvPanelResult"] | null>(null);
  const [error, setError] = useState("");
  const body = (save: boolean) => ({
    instruments,
    interval,
    align_to: clock || null,
    tolerance_hours: tolerance ? Number(tolerance) : null,
    save_as: save ? saveAs : null,
    limit: 20,
  });
  const run = async (save: boolean) => {
    try {
      setError("");
      setResult(await unwrap(api.POST("/api/v1/ohlcv/panel", { body: body(save) })));
      if (save) await qc.invalidateQueries({ queryKey: ["datasets"] });
    } catch (e) {
      setResult(null);
      setError(errorText(e));
    }
  };
  return (
    <div className="card space-y-3 p-3">
      <p className="text-sm text-muted">
        Turn the {instruments.length} instruments into one panel. Markets close at different times (Hanoi 08:00 UTC, Bitcoin 00:00 UTC), so
        pick a <b className="text-fg">clock</b>: its bar ends become the panel's, and every other instrument is stamped on them with its latest
        bar that had already closed, never a later one. <code>age_s</code> says how old each stamped bar is.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">Clock (align to)</span>
          <select className="input w-52" value={clock} onChange={(e) => setClock(e.target.value)}>
            <option value="">none: keep each bar's own time</option>
            {instruments.map((i) => <option key={i}>{i}</option>)}
          </select>
        </label>
        <label className="text-sm"><span className="mb-0.5 block text-xs text-muted">Max age (hours)</span>
          <input className="input w-28" placeholder="auto" value={tolerance} onChange={(e) => setTolerance(e.target.value)} />
        </label>
        <button className="btn" onClick={() => void run(false)}>Preview</button>
        <input className="input w-48" placeholder="save as…" value={saveAs} onChange={(e) => setSaveAs(e.target.value)} />
        <button className="btn btn-primary" disabled={!saveAs} onClick={() => void run(true)}>Save as dataset</button>
      </div>
      {error && <pre className="whitespace-pre-wrap text-sm text-bad">{error}</pre>}
      {result && (
        <>
          {result.saved && <div className="text-sm text-good">Saved <Link className="text-accent" to={`/datasets/${result.saved.id}`}>{result.saved.id}</Link> ({result.total.toLocaleString()} rows). Pick it as the dataset in <Link className="text-accent" to="/alphas">Alpha Studio</Link>.</div>}
          <table className="grid">
            <thead><tr><th>Instrument</th><th>Market</th><th>Source</th><th>Stored bars</th><th>Panel rows</th><th>Period</th></tr></thead>
            <tbody>
              {result.instruments.map((i) => (
                <tr key={i.instrument}><td className="font-medium">{i.instrument}{i.clock && <span className="ml-2 rounded bg-accent/20 px-1 text-[10px] text-accent">clock</span>}</td><td>{i.market}</td><td className="text-muted">{i.source}</td><td>{i.rows.toLocaleString()}</td><td>{i.panel_rows?.toLocaleString()}</td><td className="text-muted">{i.first.slice(0, 10)} → {i.last.slice(0, 10)}</td></tr>
              ))}
            </tbody>
          </table>
          <DataTable columns={result.columns} rows={result.rows} max="14rem" />
        </>
      )}
    </div>
  );
}
