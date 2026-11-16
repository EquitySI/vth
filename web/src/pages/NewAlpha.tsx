import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, Dices } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorText, unwrap, type Schemas } from "../api/client";
import { useOhlcvCatalog } from "../api/hooks";
import { DataTable } from "../components/DataTable";
import { Page } from "../components/Layout";
import { Badge, Empty, Loading, MultiSelect } from "../components/ui";
import { day } from "../lib/format";

type Series = Schemas["OhlcvSeries"];
type Preview = Schemas["OhlcvPanelResult"];
type Step = 1 | 2 | 3;

const SIZES = ["1m", "5m", "15m", "30m", "1h", "4h", "1d"];
const SEC: Record<string, number> = { "1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400 };
const TEMPLATES = [
  { id: "trend", label: "Trend", about: "Follow the target's EMA trend, long or short" },
  { id: "mean_reversion", label: "Mean reversion", about: "Fade the target's stretch from its recent mean" },
  { id: "spread", label: "Spread", about: "Trade the target against a reference instrument", needsTwo: true },
  { id: "cross_sectional", label: "Cross-section", about: "Long the strongest, short the weakest of every instrument" },
  { id: "blank", label: "Blank", about: "A flat position until you write the rule" },
];
const key = (s: Series) => `${s.instrument}|${s.interval}`;

function Stepper({ step, go, can }: { step: Step; go: (s: Step) => void; can: [boolean, boolean, boolean] }) {
  const items = ["Select datasets", "Transform & merge", "Alpha code"];
  return (
    <ol className="flex flex-wrap items-center gap-2">
      {items.map((label, i) => {
        const n = (i + 1) as Step;
        const done = n < step;
        return (
          <li key={label} className="flex items-center gap-2">
            <button disabled={!can[i]} onClick={() => go(n)} className={`chip ${step === n ? "on" : ""}`} aria-current={step === n ? "step" : undefined}>
              <span className={`inline-flex h-5 w-5 items-center justify-center rounded-full text-[11px] ${step === n ? "bg-accent text-white" : done ? "bg-good-bg text-good" : "bg-panel2"}`}>{done ? <Check size={11} /> : n}</span>
              {label}
            </button>
            {i < 2 && <span className="text-faint">→</span>}
          </li>
        );
      })}
    </ol>
  );
}

/** Step 1: tick the stored series (an instrument at a bar size) the alpha should read. */
function SelectDatasets({ series, ticked, setTicked }: { series: Series[]; ticked: string[]; setTicked: (v: string[]) => void }) {
  const [markets, setMarkets] = useState<string[]>([]);
  const [sizes, setSizes] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const allMarkets = useMemo(() => [...new Set(series.map((s) => s.market))].sort(), [series]);
  const allSizes = useMemo(() => [...new Set(series.map((s) => s.interval))].sort((a, b) => SEC[a]! - SEC[b]!), [series]);
  const shown = series.filter((s) => (!markets.length || markets.includes(s.market)) && (!sizes.length || sizes.includes(s.interval)) && (!search || s.instrument.includes(search.toUpperCase())));
  const toggle = (k: string) => setTicked(ticked.includes(k) ? ticked.filter((x) => x !== k) : [...ticked, k]);
  const allShown = shown.length > 0 && shown.every((s) => ticked.includes(key(s)));
  return (
    <div className="flex flex-col gap-3">
      <p className="text-muted">Pick the stored bars the alpha needs. The same instrument can be stored at several bar sizes (1-minute and daily): tick the ones you want, and the next step brings them to one size.</p>
      <div className="card flex flex-wrap items-center gap-2 p-3">
        <input className="input !w-56" type="search" placeholder="Search instrument" aria-label="Search instrument" value={search} onChange={(e) => setSearch(e.target.value)} />
        <MultiSelect label="Market" options={allMarkets} value={markets} onChange={setMarkets} />
        <MultiSelect label="Bar size" options={allSizes} value={sizes} onChange={setSizes} />
        <span className="ml-auto text-muted">{ticked.length} ticked · {shown.length} shown</span>
      </div>
      <div className="card max-h-[52vh] overflow-auto">
        <table className="grid">
          <thead><tr>
            <th className="c" style={{ width: 34 }}><input type="checkbox" aria-label="Tick every series shown" checked={allShown} onChange={() => setTicked(allShown ? ticked.filter((k) => !shown.some((s) => key(s) === k)) : [...new Set([...ticked, ...shown.map(key)])])} /></th>
            <th>Instrument</th><th>Bar size</th><th>Market</th><th>Source</th><th className="r">Bars</th><th>Period</th>
          </tr></thead>
          <tbody>
            {shown.map((s) => (
              <tr key={key(s)} className={`cursor-pointer ${ticked.includes(key(s)) ? "sel" : ""}`} onClick={() => toggle(key(s))}>
                <td className="c"><input type="checkbox" aria-label={`${s.instrument} ${s.interval}`} checked={ticked.includes(key(s))} onChange={() => toggle(key(s))} onClick={(e) => e.stopPropagation()} /></td>
                <td className="font-medium">{s.instrument}</td>
                <td><Badge kind={s.interval === "1d" ? "" : "accent"}>{s.interval}</Badge></td>
                <td>{s.market}</td><td className="text-muted">{s.source}</td>
                <td className="num r">{s.rows.toLocaleString()}</td>
                <td className="text-muted">{day(s.first)} → {day(s.last)}</td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={7}><Empty>Nothing stored matches. <Link className="text-accent" to="/datasets/download">Download data</Link>.</Empty></td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}

interface Form { interval: string; readAt: Record<string, string>; clock: string; tolerance: string; start: string; end: string }

const defaultSize = (byInstrument: Map<string, string[]>): string => {
  // the coarsest of each instrument's finest ticked size: nothing has to be stamped
  const finest = [...byInstrument.values()].map((s) => [...s].sort((a, b) => SEC[a]! - SEC[b]!)[0]!);
  return finest.sort((a, b) => SEC[b]! - SEC[a]!)[0] ?? "1d";
};

/** Step 2: one bar size, one source size per instrument, a clock; the panel is previewed as it is built. */
function Transform({ ticked, form, setForm, preview, loading, error }: { ticked: Series[]; form: Form; setForm: (f: Form) => void; preview?: Preview; loading: boolean; error: string }) {
  const byInstrument = useMemo(() => {
    const m = new Map<string, string[]>();
    for (const s of ticked) m.set(s.instrument, [...(m.get(s.instrument) ?? []), s.interval]);
    return m;
  }, [ticked]);
  const names = [...byInstrument.keys()];
  const info = new Map((preview?.instruments ?? []).map((i) => [i.instrument, i]));
  const set = (patch: Partial<Form>) => setForm({ ...form, ...patch });
  return (
    <div className="flex flex-col gap-4">
      <p className="text-muted">The alpha sees <b className="text-fg">one</b> panel <code>df</code> with one bar size. Finer bars are <b className="text-fg">resampled</b> up to it (1-minute to 1-hour: first open, high, low, last close, summed volume). Coarser bars (a daily index beside minute futures) are <b className="text-fg">stamped</b> on the <b className="text-fg">clock</b> instrument's bars with their latest bar that had already closed, never a later one; <code>age_s</code> says how old it is.</p>
      <div className="card flex flex-wrap items-end gap-4 p-3">
        <label><span className="mb-1 block text-xs text-muted">Panel bar size</span>
          <select className="input !w-28" aria-label="Panel bar size" value={form.interval} onChange={(e) => set({ interval: e.target.value })}>{SIZES.map((s) => <option key={s}>{s}</option>)}</select>
        </label>
        <label><span className="mb-1 block text-xs text-muted">Clock (rows follow its bars)</span>
          <select className="input !w-52" aria-label="Clock" value={form.clock} onChange={(e) => set({ clock: e.target.value })}>
            <option value="">none: keep each bar's own time</option>{names.map((n) => <option key={n}>{n}</option>)}
          </select>
        </label>
        <label><span className="mb-1 block text-xs text-muted">Max age of a stamped bar (hours)</span>
          <input className="input !w-28" inputMode="decimal" placeholder="auto" aria-label="Max age" value={form.tolerance} onChange={(e) => set({ tolerance: e.target.value })} />
        </label>
        <label><span className="mb-1 block text-xs text-muted">From</span><input className="input !w-40" type="date" aria-label="From" value={form.start} onChange={(e) => set({ start: e.target.value })} /></label>
        <label><span className="mb-1 block text-xs text-muted">To</span><input className="input !w-40" type="date" aria-label="To" value={form.end} onChange={(e) => set({ end: e.target.value })} /></label>
      </div>
      <div className="card overflow-x-auto">
        <table className="grid">
          <thead><tr><th>Instrument</th><th>Ticked sizes</th><th>Read at</th><th>Result</th><th className="r">Stored bars</th><th className="r">Panel rows</th></tr></thead>
          <tbody>
            {names.map((n) => {
              const sizes = byInstrument.get(n)!;
              const i = info.get(n);
              return (
                <tr key={n}>
                  <td className="font-medium">{n}{form.clock === n && <span className="ml-2"><Badge kind="accent">clock</Badge></span>}</td>
                  <td>{sizes.map((s) => <span key={s} className="mr-1"><Badge>{s}</Badge></span>)}</td>
                  <td>
                    {sizes.length > 1 ? (
                      <select className="input !w-24" aria-label={`Read ${n} at`} value={form.readAt[n] ?? ""} onChange={(e) => { const r = { ...form.readAt }; if (e.target.value) r[n] = e.target.value; else delete r[n]; set({ readAt: r }); }}>
                        <option value="">auto</option>{sizes.map((s) => <option key={s}>{s}</option>)}
                      </select>
                    ) : <span className="text-muted">{sizes[0]}</span>}
                  </td>
                  <td>{i ? i.stamped ? <Badge kind="warn" title="Its latest closed bar is stamped on each clock bar">stamped from {i.read_at}</Badge> : i.resampled ? <Badge kind="accent">resampled from {i.read_at}</Badge> : <Badge kind="up">as stored</Badge> : <span className="faint">–</span>}</td>
                  <td className="num r">{i?.rows.toLocaleString() ?? "–"}</td>
                  <td className="num r">{i?.panel_rows?.toLocaleString() ?? "–"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {loading && <Loading label="Building the panel…" />}
      {error && <pre className="whitespace-pre-wrap rounded-lg bg-bad-bg p-3 text-bad">{error}</pre>}
      {preview && !error && (
        <div className="card p-3">
          <div className="mb-2 flex flex-wrap items-center gap-3"><b>df</b><span className="text-muted">{preview.total.toLocaleString()} rows · {preview.instruments.length} symbols · {preview.interval} bars</span><span className="mono text-xs text-faint">columns: {preview.columns.filter((c) => c !== "datetime" && c !== "symbol").join(", ")}</span></div>
          <DataTable columns={preview.columns} rows={preview.rows} max="15rem" />
        </div>
      )}
    </div>
  );
}

/** The source with the generated data block tinted, so it is clear what the UI wrote and what is yours. */
function Code({ source }: { source: string }) {
  const lines = source.split("\n");
  let inBlock = false;
  return (
    <pre className="card max-h-[52vh] overflow-auto p-3 font-mono text-xs leading-5">
      {lines.map((l, i) => {
        if (l.startsWith("    data={")) inBlock = true;
        const tint = inBlock;
        if (inBlock && l === "    },") inBlock = false;
        return <div key={i} className={tint ? "bg-accent-bg" : ""}><span className="mr-3 inline-block w-7 select-none text-right text-faint">{i + 1}</span>{l}</div>;
      })}
    </pre>
  );
}

export function NewAlpha() {
  const nav = useNavigate();
  const catalog = useOhlcvCatalog();
  const series = catalog.data?.series ?? [];
  const [step, setStep] = useState<Step>(1);
  const [ticked, setTicked] = useState<string[]>([]);
  const chosen = useMemo(() => series.filter((s) => ticked.includes(key(s))), [series, ticked]);
  const byInstrument = useMemo(() => {
    const m = new Map<string, string[]>();
    for (const s of chosen) m.set(s.instrument, [...(m.get(s.instrument) ?? []), s.interval]);
    return m;
  }, [chosen]);
  const [form, setForm] = useState<Form>({ interval: "1d", readAt: {}, clock: "", tolerance: "", start: "", end: "" });
  const [touched, setTouched] = useState(false); // the user chose a size: stop suggesting one

  // entering step 2 suggests a bar size and a clock once; edits are the user's
  useEffect(() => {
    if (step !== 2 || touched || byInstrument.size === 0) return;
    setForm((f) => ({ ...f, interval: defaultSize(byInstrument), clock: f.clock && byInstrument.has(f.clock) ? f.clock : [...byInstrument.keys()][0]! }));
  }, [step, byInstrument, touched]);
  const names = [...byInstrument.keys()];
  const selection = useMemo(() => ({
    instruments: names,
    interval: form.interval,
    read_at: Object.keys(form.readAt).length ? form.readAt : null,
    align_to: form.clock || null,
    tolerance_hours: form.tolerance && Number(form.tolerance) > 0 ? Number(form.tolerance) : null,
    start: form.start || null,
    end: form.end || null,
    limit: 8,
  }), [names.join(","), form]); // eslint-disable-line react-hooks/exhaustive-deps
  const preview = useQuery({
    queryKey: ["wizard-panel", JSON.stringify(selection)],
    enabled: step >= 2 && names.length > 0,
    retry: false,
    queryFn: () => unwrap(api.POST("/api/v1/ohlcv/panel", { body: selection })),
  });
  // the recipe pins the stored size of every instrument that is not stored at the panel's, so it stays the same when more data arrives
  const recipe = useMemo(() => {
    const read_at: Record<string, string> = { ...form.readAt };
    for (const i of preview.data?.instruments ?? []) if (i.read_at !== form.interval && !read_at[i.instrument]) read_at[i.instrument] = i.read_at;
    const r: Record<string, unknown> = { instruments: names, interval: form.interval };
    if (Object.keys(read_at).length) r.read_at = read_at;
    if (form.clock) r.align_to = form.clock;
    if (selection.tolerance_hours) r.tolerance_hours = selection.tolerance_hours;
    if (form.start) r.start = form.start;
    if (form.end) r.end = form.end;
    return r;
  }, [names.join(","), form, preview.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const [name, setName] = useState("");
  const [template, setTemplate] = useState("trend");
  const [error, setError] = useState("");
  const roll = async () => setName((await unwrap(api.GET("/api/v1/alphas/suggest-name"))).name);
  useEffect(() => { if (step === 3 && !name) void roll(); }, [step]); // eslint-disable-line react-hooks/exhaustive-deps
  const source = useQuery({
    queryKey: ["wizard-source", name, template, JSON.stringify(recipe)],
    enabled: step === 3 && !!name,
    retry: false,
    queryFn: () => unwrap(api.POST("/api/v1/alphas/preview", { body: { name, template, data: recipe } })),
  });
  const create = async () => {
    try {
      setError("");
      const made = await unwrap(api.POST("/api/v1/alphas", { body: { name, template, data: recipe } }));
      nav(`/alphas/${made.name}`);
    } catch (e) {
      setError(errorText(e));
    }
  };
  const ok2 = !!preview.data && !preview.error;
  const can: [boolean, boolean, boolean] = [true, ticked.length > 0, ticked.length > 0 && ok2];
  const goNext = () => setStep((step + 1) as Step);

  return (
    <Page title="New alpha" sub="Choose the data, bring it to one panel, then the alpha starts from a block that builds df." actions={<Link className="btn" to="/alphas"><ArrowLeft size={14} /> Alphas</Link>}>
      <Stepper step={step} go={setStep} can={can} />
      {catalog.isLoading && <Loading />}
      {catalog.data && step === 1 && <SelectDatasets series={series} ticked={ticked} setTicked={setTicked} />}
      {step === 2 && <Transform ticked={chosen} form={form} setForm={(f) => { setTouched(true); setForm(f); }} preview={preview.data} loading={preview.isFetching} error={preview.error ? errorText(preview.error) : ""} />}
      {step === 3 && (
        <div className="flex flex-col gap-4">
          <div className="card flex flex-wrap items-end gap-3 p-3">
            <label className="min-w-64"><span className="mb-1 block text-xs text-muted">Name (a readable random one; change it if you like)</span>
              <input className="input mono" aria-label="Alpha name" value={name} onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_"))} />
            </label>
            <button className="btn" onClick={() => void roll()} title="Another name"><Dices size={14} /> Another name</button>
            <span className="text-muted">{names.length} instruments · {form.interval} bars{form.clock ? ` · clock ${form.clock}` : ""}</span>
          </div>
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
            {TEMPLATES.map((t) => {
              const off = t.needsTwo && names.length < 2;
              return (
                <button key={t.id} disabled={off} onClick={() => setTemplate(t.id)} aria-pressed={template === t.id} className={`card p-3 text-left ${template === t.id ? "!border-accent bg-accent-bg" : "hover:bg-hover"} ${off ? "opacity-50" : ""}`}>
                  <div className="font-semibold">{t.label}</div><div className="mt-0.5 text-xs text-muted">{off ? "needs two instruments" : t.about}</div>
                </button>
              );
            })}
          </div>
          {source.isLoading && <Loading label="Writing the code…" />}
          {source.error && <pre className="whitespace-pre-wrap rounded-lg bg-bad-bg p-3 text-bad">{errorText(source.error)}</pre>}
          {source.data && <><p className="text-xs text-muted"><span className="rounded bg-accent-bg px-1.5 py-0.5 text-accent">tinted</span> lines are the data block generated from your choices; the rest is a starting point to edit in Alpha Studio.</p><Code source={source.data.source} /></>}
          {error && <pre className="whitespace-pre-wrap text-bad">{error}</pre>}
        </div>
      )}
      <div className="flex items-center justify-between">
        <button className="btn" disabled={step === 1} onClick={() => setStep((step - 1) as Step)}><ArrowLeft size={14} /> Back</button>
        {step < 3 ? (
          <button className="btn btn-primary" disabled={step === 1 ? ticked.length === 0 : !ok2} onClick={goNext}>Next <ArrowRight size={14} /></button>
        ) : (
          <button className="btn btn-primary" disabled={!name || !source.data} onClick={() => void create()}>Create alpha and open it</button>
        )}
      </div>
    </Page>
  );
}
