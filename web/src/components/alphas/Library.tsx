import { Code2, FileCode2 } from "lucide-react";
import { useMemo } from "react";
import { Link } from "react-router-dom";
import type { Schemas } from "../../api/client";
import { ago, DASH, metric, metricTone } from "../../lib/format";
import { useQs } from "../../lib/query";
import { recipeLine, recipeOf } from "../../lib/recipe";
import { Badge, Empty, MultiSelect, Segmented } from "../ui";

type Row = Schemas["LibraryRow"];
type RunsMode = "all" | "with" | "none";

const COLS: { key: string; label: string; metric?: string; about?: string }[] = [
  { key: "sharpe_ratio", label: "Sharpe", metric: "sharpe_ratio", about: "Annualised return per unit of volatility" },
  { key: "sortino_ratio", label: "Sortino", metric: "sortino_ratio", about: "Like Sharpe, penalising only downside" },
  { key: "total_return", label: "Return", metric: "total_return" },
  { key: "cagr", label: "CAGR", metric: "cagr" },
  { key: "max_drawdown", label: "Max DD", metric: "max_drawdown", about: "Worst fall from a peak" },
  { key: "calmar_ratio", label: "Calmar", metric: "calmar_ratio", about: "CAGR divided by max drawdown" },
  { key: "turnover", label: "Turnover", metric: "turnover" },
  { key: "trades", label: "Trades", metric: "trades" },
];
const NUMBER_FILTERS = [
  { id: "min_sharpe", label: "Sharpe ≥", hint: "any" },
  { id: "min_return", label: "Return % ≥", hint: "any" },
  { id: "min_dd", label: "Max DD % ≥", hint: "e.g. -30" },
  { id: "max_turnover", label: "Turnover ≤", hint: "any" },
];

const val = (r: Row, key: string): number | null => (r.metrics ? (r.metrics[key] ?? null) : null);
const parse = (s: string): number | null => (s.trim() === "" || !Number.isFinite(Number(s)) ? null : Number(s));

export const shortName = (n: string) => n;

/**
 * The alpha library: every alpha file with the facts of its latest backtest, searched, filtered and sorted in the page.
 * Everything is in the address (a filtered view is a link). A click on a row opens its dialog; a tick puts it in the pool.
 */
export function Library({ rows, pool, onPool, onOpen }: { rows: Row[]; pool: string[]; onPool: (ids: string[]) => void; onOpen: (name: string) => void }) {
  const q = useQs();
  const profiles = useMemo(() => [...new Set(rows.flatMap((r) => r.profiles))].sort(), [rows]);
  const datasets = useMemo(() => [...new Set(rows.flatMap((r) => r.datasets))].sort(), [rows]);
  const search = q.get("q").toLowerCase();
  const wantProfiles = q.list("profile");
  const wantDatasets = q.list("dataset");
  const mode = (q.get("runs") || "all") as RunsMode;
  const [sortKey = "modified", sortDir = "desc"] = (q.get("sort") || "modified:desc").split(":");
  const lim = { sharpe: parse(q.get("min_sharpe")), ret: parse(q.get("min_return")), dd: parse(q.get("min_dd")), turn: parse(q.get("max_turnover")) };
  const filtered = lim.sharpe != null || lim.ret != null || lim.dd != null || lim.turn != null;
  const active = !!(search || wantProfiles.length || wantDatasets.length || mode !== "all" || filtered);

  const shown = useMemo(() => {
    const keep = rows.filter((r) => {
      if (search && !`${r.name} ${r.description} ${r.file ?? ""}`.toLowerCase().includes(search)) return false;
      if (wantProfiles.length && !r.profiles.some((p) => wantProfiles.includes(p))) return false;
      if (wantDatasets.length && !r.datasets.some((d) => wantDatasets.includes(d))) return false;
      if (mode === "with" && r.succeeded === 0) return false;
      if (mode === "none" && r.succeeded > 0) return false;
      if (filtered) {
        if (!r.metrics) return false;
        if (lim.sharpe != null && !((val(r, "sharpe_ratio") ?? -Infinity) >= lim.sharpe)) return false;
        if (lim.ret != null && !((val(r, "total_return") ?? -Infinity) * 100 >= lim.ret)) return false;
        if (lim.dd != null && !((val(r, "max_drawdown") ?? -Infinity) * 100 >= lim.dd)) return false;
        if (lim.turn != null && !((val(r, "turnover") ?? Infinity) <= lim.turn)) return false;
      }
      return true;
    });
    const dir = sortDir === "asc" ? 1 : -1;
    const key = (r: Row): number | string | null =>
      sortKey === "name" ? r.name : sortKey === "modified" ? (r.modified ?? "") : sortKey === "last_run" ? (r.last_run?.created ?? "") : sortKey === "runs" ? r.runs : val(r, sortKey);
    return [...keep].sort((a, b) => {
      const x = key(a), y = key(b);
      if (x == null && y == null) return a.name.localeCompare(b.name);
      if (x == null) return 1; // no value always last
      if (y == null) return -1;
      return (x < y ? -1 : x > y ? 1 : 0) * dir || a.name.localeCompare(b.name);
    });
  }, [rows, search, wantProfiles.join(","), wantDatasets.join(","), mode, sortKey, sortDir, filtered, lim.sharpe, lim.ret, lim.dd, lim.turn]); // eslint-disable-line react-hooks/exhaustive-deps

  const sortBy = (key: string, textual = false) => q.set({ sort: sortKey === key ? `${key}:${sortDir === "desc" ? "asc" : "desc"}` : `${key}:${textual ? "asc" : "desc"}` });
  const Th = ({ k, children, title, text = false, cls = "" }: { k: string; children: React.ReactNode; title?: string; text?: boolean; cls?: string }) => (
    <th className={`sort ${sortKey === k ? "sorted" : ""} ${cls}`} title={title} onClick={() => sortBy(k, text)}>
      {children}{sortKey === k ? (sortDir === "desc" ? " ↓" : " ↑") : ""}
    </th>
  );
  const allShown = shown.length > 0 && shown.every((r) => pool.includes(r.name));
  const toggle = (n: string) => onPool(pool.includes(n) ? pool.filter((x) => x !== n) : [...pool, n]);
  const now = Date.now();

  return (
    <div className="flex flex-col gap-3">
      <div className="card flex flex-col gap-2.5 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <input className="input !w-64" type="search" placeholder="Search name, idea or file" aria-label="Search" value={q.get("q")} onChange={(e) => q.set({ q: e.target.value })} />
          <Segmented<RunsMode> label="Runs" value={mode} onChange={(v) => q.set({ runs: v === "all" ? null : v })} options={[{ id: "all", label: "All" }, { id: "with", label: "With runs" }, { id: "none", label: "No runs" }]} />
          <MultiSelect label="Profile" options={profiles} value={wantProfiles} onChange={(v) => q.set({ profile: v.join(",") })} />
          <MultiSelect label="Dataset" options={datasets} value={wantDatasets} onChange={(v) => q.set({ dataset: v.join(",") })} />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {NUMBER_FILTERS.map((f) => (
            <label key={f.id} className="flex items-center gap-1.5 text-muted">
              {f.label}
              <input className="input !w-[74px]" inputMode="decimal" placeholder={f.hint} aria-label={f.label} value={q.get(f.id)} onChange={(e) => q.set({ [f.id]: e.target.value })} />
            </label>
          ))}
          <button className="chip" disabled={!active} onClick={() => q.set({ q: null, runs: null, profile: null, dataset: null, min_sharpe: null, min_return: null, min_dd: null, max_turnover: null })}>Reset</button>
          <span className="ml-auto text-muted">{shown.length} of {rows.length} alphas · {rows.filter((r) => r.succeeded > 0).length} with runs</span>
        </div>
      </div>

      <div className="card overflow-x-auto">
        <table className="grid">
          <thead>
            <tr>
              <th className="c" style={{ width: 34 }}><input type="checkbox" aria-label="Add every alpha shown to the pool" checked={allShown} onChange={() => onPool(allShown ? pool.filter((n) => !shown.some((r) => r.name === n)) : [...new Set([...pool, ...shown.map((r) => r.name)])])} /></th>
              <Th k="name" text>Alpha</Th>
              <th>Last run on</th>
              <Th k="last_run" title="When the latest backtest ran">Last run</Th>
              {COLS.map((c) => <Th key={c.key} k={c.key} title={c.about} cls="r">{c.label}</Th>)}
              <Th k="runs" cls="r">Runs</Th>
              <th />
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.name} className={`cursor-pointer ${pool.includes(r.name) ? "sel" : ""}`} onClick={() => onOpen(r.name)}>
                <td className="c" onClick={(e) => e.stopPropagation()}><input type="checkbox" aria-label={`Add ${r.name} to the pool`} checked={pool.includes(r.name)} onChange={() => toggle(r.name)} /></td>
                <td className="max-w-[420px]">
                  <div className="flex items-center gap-2"><FileCode2 size={14} className="shrink-0 text-faint" /><b className="truncate">{r.name}</b>{r.error && <Badge kind="down" title={r.error}>error</Badge>}</div>
                  <div className="truncate text-muted" title={r.description}>{r.description || <span className="faint">no description</span>}</div>
                  {recipeOf(r.data) && <div className="mt-0.5"><Badge kind="accent" title={`Its df is built from: ${recipeOf(r.data)!.instruments.join(", ")}`}>data · {recipeLine(recipeOf(r.data)!)}</Badge></div>}
                  <div className="mono truncate text-[11px] text-faint" title={r.params.map((p) => `${p.name}=${JSON.stringify(p.default)}`).join(", ")}>{r.file} · {r.params.length} parameter{r.params.length === 1 ? "" : "s"}</div>
                </td>
                <td>{r.last_run ? <div className="flex flex-col gap-0.5"><span className="truncate text-xs">{r.last_run.dataset}</span><span className="text-[11px] text-faint">{r.last_run.profile}</span></div> : <span className="faint">{DASH}</span>}</td>
                <td className="whitespace-nowrap">{r.last_run ? <><div className="num">{r.last_run.created.slice(0, 10)}</div><div className="text-[11px] text-faint">{ago(r.last_run.created, now)}</div></> : <span className="faint">never run</span>}</td>
                {COLS.map((c) => {
                  const v = val(r, c.key);
                  return <td key={c.key} className={`num r ${metricTone(c.metric!, v)}`}>{metric(c.metric!, v)}</td>;
                })}
                <td className="num r">{r.runs}{r.runs > r.succeeded && <span className="text-faint" title="failed or cancelled"> ({r.runs - r.succeeded}✕)</span>}</td>
                <td className="whitespace-nowrap text-right" onClick={(e) => e.stopPropagation()}>
                  <Link className="iconbtn inline-flex" to={`/alphas/${r.name}`} title="Open in Alpha Studio" aria-label={`Open ${r.name} in Alpha Studio`}><Code2 size={14} /></Link>
                </td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={COLS.length + 6}><Empty>{rows.length === 0 ? "No alphas yet. Create one with New alpha." : "No alpha matches the filters."}</Empty></td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
