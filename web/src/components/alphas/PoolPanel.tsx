import { Fragment, useMemo } from "react";
import type { Schemas } from "../../api/client";
import { usePool } from "../../api/hooks";
import { errorText } from "../../api/client";
import { colorOf, DASH, num, pct, tone } from "../../lib/format";
import { Chart, type Line } from "../Chart";
import { Empty, Loading, Stat } from "../ui";

type Pool = Schemas["PoolResult"];

function Heat({ alphas, matrix, counts, onOpen }: { alphas: string[]; matrix: Pool["matrix"]; counts: Pool["counts"]; onOpen: (n: string) => void }) {
  const n = alphas.length;
  const bg = (r: number | null) => (r == null ? "transparent" : `color-mix(in srgb, var(${r >= 0 ? "--bad" : "--accent"}) ${Math.round(Math.min(1, Math.abs(r)) * 78)}%, transparent)`);
  return (
    <div>
      <div className="heat" style={{ gridTemplateColumns: `minmax(120px, 210px) repeat(${n}, minmax(${n > 12 ? 22 : 40}px, ${n > 6 ? 64 : 84}px))` }}>
        <div />
        {alphas.map((_, j) => <div key={j} className="hd !justify-center" title={alphas[j]}><i className="swatch !mr-1" style={{ background: colorOf(j) }} />{j + 1}</div>)}
        {alphas.map((a, i) => (
          <Fragment key={a}>
            <div className="hd cursor-pointer hover:text-fg" title={`${a}: open`} onClick={() => onOpen(a)}><i className="swatch" style={{ background: colorOf(i) }} />{i + 1}. {a}</div>
            {alphas.map((b, j) => {
              const r = matrix[i]![j] ?? null;
              return (
                <div key={b} style={{ background: bg(r) }} title={`${a} × ${b}\ncorrelation ${r == null ? "n/a" : r.toFixed(3)} over ${counts[i]![j]} common days`}>
                  {n <= 14 ? (r == null ? DASH : r.toFixed(2)) : ""}
                </div>
              );
            })}
          </Fragment>
        ))}
      </div>
      <p className="mt-2 text-xs text-faint">Pearson correlation of daily returns on the days each pair has. <span style={{ color: "var(--bad)" }}>Red</span>: they move together; <span style={{ color: "var(--accent)" }}>blue</span>: against each other. Hover a cell for the pair and the days.</p>
    </div>
  );
}

/** The pool: the ticked alphas compared. How they move together, the equal-weight pool against each one, and what adds least correlation. */
export function PoolPanel({ pool, onPool, onOpen }: { pool: string[]; onPool: (ids: string[]) => void; onOpen: (n: string) => void }) {
  const q = usePool(pool);
  const d = q.data;
  const lines: Line[] = useMemo(() => {
    if (!d) return [];
    const mk = (name: string, color: string, values: (number | null)[], width: 1 | 2 | 3 | 4 = 1): Line => ({ name, color, times: d.dates.map((x) => `${x}T00:00:00Z`), values, width });
    return [...d.alphas.map((a, i) => mk(`${i + 1}`, colorOf(i), d.curves[a] ?? [])), mk("pool", "#8c96a8", d.pool.curve, 3)];
  }, [d]);

  if (!pool.length) return <Empty>The pool is empty. Tick alphas in the Library (or use Add to pool in an alpha's dialog) to compare them.</Empty>;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-muted">{pool.length} alpha{pool.length === 1 ? "" : "s"} in the pool</span>
        <button className="chip" onClick={() => onPool([])}>Clear the pool</button>
        <span className="text-xs text-faint">Each alpha is its latest successful backtest. The pool holds equal weight in every alpha that traded the day.</span>
      </div>
      {q.isError && <pre className="whitespace-pre-wrap text-bad">{errorText(q.error)}</pre>}
      {q.isLoading && <Loading label="Reading the daily returns…" />}
      {d && (
        <>
          {d.missing.length > 0 && <div className="card border-warn p-3 text-warn">No successful backtest for {d.missing.join(", ")}: not in the comparison. Run them from Alpha Studio.</div>}
          <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-6">
            <Stat label="Pool Sharpe" tone={(d.pool.sharpe ?? 0) >= 1 ? "up" : "flat"}>{num(d.pool.sharpe)}</Stat>
            <Stat label="Annual return" tone={tone(d.pool.annual_return)}>{pct(d.pool.annual_return)}</Stat>
            <Stat label="Total return" tone={tone(d.pool.total_return)}>{pct(d.pool.total_return)}</Stat>
            <Stat label="Max drawdown" tone="down">{pct(d.pool.mdd, 1, false)}</Stat>
            <Stat label="Days">{d.pool.days.toLocaleString()}</Stat>
            <Stat label="Period"><span className="text-sm">{d.pool.start ? `${d.pool.start.slice(2)} → ${(d.pool.end ?? "").slice(2)}` : DASH}</span></Stat>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            <section className="card p-4">
              <h3 className="mb-3 font-semibold">Correlation</h3>
              <Heat alphas={d.alphas} matrix={d.matrix} counts={d.counts} onOpen={onOpen} />
            </section>
            <section className="card p-4">
              <h3 className="mb-3 font-semibold">Compounded return</h3>
              <Chart lines={lines} height={330} percent />
              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
                {d.alphas.map((a, i) => <span key={a} className="cursor-pointer text-muted hover:text-fg" onClick={() => onOpen(a)}><i className="swatch" style={{ background: colorOf(i) }} />{i + 1}. {a}</span>)}
                <span className="text-muted"><i className="swatch" style={{ background: "#8c96a8" }} /><b>pool</b> (thick)</span>
              </div>
            </section>
          </div>
          <section className="card overflow-x-auto">
            <h3 className="px-4 pt-3 font-semibold">Members</h3>
            <table className="grid">
              <thead><tr><th>Alpha</th><th>Run</th><th className="r">Days</th><th className="r">Return</th><th className="r">Sharpe</th><th className="r" title="Mean of the absolute correlations with the rest of the pool">Avg |corr|</th><th /></tr></thead>
              <tbody>
                {d.members.map((m, i) => (
                  <tr key={m.alpha} className="cursor-pointer" onClick={() => onOpen(m.alpha)}>
                    <td><b><i className="swatch" style={{ background: colorOf(i) }} />{m.alpha}</b></td>
                    <td className="mono text-xs text-muted">{m.run}</td>
                    <td className="num r">{m.days}</td>
                    <td className={`num r ${tone(m.total_return)}`}>{pct(m.total_return)}</td>
                    <td className={`num r ${tone(m.sharpe)}`}>{num(m.sharpe)}</td>
                    <td className="num r">{num(m.mean_abs_corr)}</td>
                    <td className="r" onClick={(e) => e.stopPropagation()}><button className="chip" onClick={() => onPool(pool.filter((x) => x !== m.alpha))}>Remove</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <section className="card overflow-x-auto">
            <h3 className="px-4 pt-3 font-semibold">Add what moves least with the pool <span className="font-normal text-muted">{d.candidates ? `${d.candidates} candidates with a backtest` : ""}</span></h3>
            {d.suggestions.length === 0 ? <div className="p-4 text-muted">No other alpha has a successful backtest to compare.</div> : (
              <table className="grid">
                <thead><tr><th>Alpha</th><th className="r">Sharpe</th><th className="r">Return</th><th className="r" title="The highest absolute correlation with any member">Max |corr|</th><th className="r">Avg |corr|</th><th className="r" title="Correlation with the equal-weight pool">With pool</th><th /></tr></thead>
                <tbody>
                  {d.suggestions.map((s) => (
                    <tr key={s.alpha} className="cursor-pointer" onClick={() => onOpen(s.alpha)}>
                      <td><b>{s.alpha}</b></td>
                      <td className={`num r ${tone(s.sharpe)}`}>{num(s.sharpe)}</td>
                      <td className={`num r ${tone(s.total_return)}`}>{pct(s.total_return)}</td>
                      <td className="num r">{num(s.max_corr)}</td>
                      <td className="num r">{num(s.mean_abs_corr)}</td>
                      <td className="num r">{num(s.pool_corr)}</td>
                      <td className="r" onClick={(e) => e.stopPropagation()}><button className="chip on" onClick={() => onPool([...pool, s.alpha])}>Add</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
    </div>
  );
}
