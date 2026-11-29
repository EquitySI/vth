import { Fragment, useMemo } from "react";
import type { Schemas } from "../../api/client";
import { usePool } from "../../api/hooks";
import { errorText } from "../../api/client";
import { colorOf, DASH, num, pct, tone } from "../../lib/format";
import { useI18n } from "../../lib/i18n";
import { Chart, type Line } from "../Chart";
import { Empty, Loading, Stat } from "../ui";
import { Combiner } from "./Combiner";

type Pool = Schemas["PoolResult"];

function Heat({ alphas, matrix, counts, onOpen }: { alphas: string[]; matrix: Pool["matrix"]; counts: Pool["counts"]; onOpen: (n: string) => void }) {
  const { t } = useI18n();
  const n = alphas.length;
  const bg = (r: number | null) => (r == null ? "transparent" : `color-mix(in srgb, var(${r >= 0 ? "--bad" : "--accent"}) ${Math.round(Math.min(1, Math.abs(r)) * 78)}%, transparent)`);
  return (
    <div>
      <div className="heat" style={{ gridTemplateColumns: `minmax(120px, 210px) repeat(${n}, minmax(${n > 12 ? 22 : 40}px, ${n > 6 ? 64 : 84}px))` }}>
        <div />
        {alphas.map((_, j) => <div key={j} className="hd !justify-center" title={alphas[j]}><i className="swatch !mr-1" style={{ background: colorOf(j) }} />{j + 1}</div>)}
        {alphas.map((a, i) => (
          <Fragment key={a}>
            <div className="hd cursor-pointer hover:text-fg" title={t("pool.openTitle", { name: a })} onClick={() => onOpen(a)}><i className="swatch" style={{ background: colorOf(i) }} />{i + 1}. {a}</div>
            {alphas.map((b, j) => {
              const r = matrix[i]![j] ?? null;
              return (
                <div key={b} style={{ background: bg(r) }} title={t("pool.cellTitle", { a, b, r: r == null ? t("shared.na") : r.toFixed(3), days: counts[i]![j]! })}>
                  {n <= 14 ? (r == null ? DASH : r.toFixed(2)) : ""}
                </div>
              );
            })}
          </Fragment>
        ))}
      </div>
      <p className="mt-2 text-xs text-faint">{t("pool.noteA")} <span style={{ color: "var(--bad)" }}>{t("pool.red")}</span>{t("pool.noteB")} <span style={{ color: "var(--accent)" }}>{t("pool.blue")}</span>{t("pool.noteC")}</p>
    </div>
  );
}

/** The pool: the ticked alphas compared. How they move together, the equal-weight pool against each one, and what adds least correlation. */
export function PoolPanel({ pool, onPool, onOpen }: { pool: string[]; onPool: (ids: string[]) => void; onOpen: (n: string) => void }) {
  const { t } = useI18n();
  const q = usePool(pool);
  const d = q.data;
  const lines: Line[] = useMemo(() => {
    if (!d) return [];
    const mk = (name: string, color: string, values: (number | null)[], width: 1 | 2 | 3 | 4 = 1): Line => ({ name, color, times: d.dates.map((x) => `${x}T00:00:00Z`), values, width });
    return [...d.alphas.map((a, i) => mk(`${i + 1}`, colorOf(i), d.curves[a] ?? [])), mk(t("pool.lineName"), "#8c96a8", d.pool.curve, 3)];
  }, [d, t]);

  if (!pool.length) return <Empty>{t("pool.empty")}</Empty>;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-muted">{t(pool.length === 1 ? "pool.countOne" : "pool.countOther", { n: pool.length })}</span>
        <button className="chip" onClick={() => onPool([])}>{t("pool.clear")}</button>
        <span className="text-xs text-faint">{t("pool.about")}</span>
      </div>
      {q.isError && <pre className="whitespace-pre-wrap text-bad">{errorText(q.error)}</pre>}
      {q.isLoading && <Loading label={t("pool.reading")} />}
      {d && (
        <>
          {d.missing.length > 0 && <div className="card border-warn p-3 text-warn">{t("pool.missing", { list: d.missing.join(", ") })}</div>}
          <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-6">
            <Stat label={t("pool.statSharpe")} tone={(d.pool.sharpe ?? 0) >= 1 ? "up" : "flat"}>{num(d.pool.sharpe)}</Stat>
            <Stat label={t("pool.statAnnual")} tone={tone(d.pool.annual_return)}>{pct(d.pool.annual_return)}</Stat>
            <Stat label={t("pool.statTotal")} tone={tone(d.pool.total_return)}>{pct(d.pool.total_return)}</Stat>
            <Stat label={t("pool.statMaxDd")} tone="down">{pct(d.pool.mdd, 1, false)}</Stat>
            <Stat label={t("pool.statDays")}>{d.pool.days.toLocaleString()}</Stat>
            <Stat label={t("shared.period")}><span className="text-sm">{d.pool.start ? `${d.pool.start.slice(2)} → ${(d.pool.end ?? "").slice(2)}` : DASH}</span></Stat>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            <section className="card p-4">
              <h3 className="mb-3 font-semibold">{t("pool.correlation")}</h3>
              <Heat alphas={d.alphas} matrix={d.matrix} counts={d.counts} onOpen={onOpen} />
            </section>
            <section className="card p-4">
              <h3 className="mb-3 font-semibold">{t("pool.compounded")}</h3>
              <Chart lines={lines} height={330} percent />
              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
                {d.alphas.map((a, i) => <span key={a} className="cursor-pointer text-muted hover:text-fg" onClick={() => onOpen(a)}><i className="swatch" style={{ background: colorOf(i) }} />{i + 1}. {a}</span>)}
                <span className="text-muted"><i className="swatch" style={{ background: "#8c96a8" }} /><b>{t("pool.lineName")}</b> {t("pool.thick")}</span>
              </div>
            </section>
          </div>
          <section className="card overflow-x-auto">
            <h3 className="px-4 pt-3 font-semibold">{t("pool.members")}</h3>
            <table className="grid">
              <thead><tr><th>{t("shared.alpha")}</th><th>{t("shared.run")}</th><th className="r">{t("pool.statDays")}</th><th className="r">{t("shared.return")}</th><th className="r">{t("shared.sharpe")}</th><th className="r" title={t("pool.avgCorrTitle")}>{t("pool.avgCorr")}</th><th /></tr></thead>
              <tbody>
                {d.members.map((m, i) => (
                  <tr key={m.alpha} className="cursor-pointer" onClick={() => onOpen(m.alpha)}>
                    <td><b><i className="swatch" style={{ background: colorOf(i) }} />{m.alpha}</b></td>
                    <td className="mono text-xs text-muted">{m.run}</td>
                    <td className="num r">{m.days}</td>
                    <td className={`num r ${tone(m.total_return)}`}>{pct(m.total_return)}</td>
                    <td className={`num r ${tone(m.sharpe)}`}>{num(m.sharpe)}</td>
                    <td className="num r">{num(m.mean_abs_corr)}</td>
                    <td className="r" onClick={(e) => e.stopPropagation()}><button className="chip" onClick={() => onPool(pool.filter((x) => x !== m.alpha))}>{t("shared.remove")}</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <Combiner key={d.alphas.join(",")} base={d} />
          <section className="card overflow-x-auto">
            <h3 className="px-4 pt-3 font-semibold">{t("pool.suggest")} <span className="font-normal text-muted">{d.candidates ? t("pool.candidates", { n: d.candidates }) : ""}</span></h3>
            {d.suggestions.length === 0 ? <div className="p-4 text-muted">{t("pool.noSuggestions")}</div> : (
              <table className="grid">
                <thead><tr><th>{t("shared.alpha")}</th><th className="r">{t("shared.sharpe")}</th><th className="r">{t("shared.return")}</th><th className="r" title={t("pool.maxCorrTitle")}>{t("pool.maxCorr")}</th><th className="r">{t("pool.avgCorr")}</th><th className="r" title={t("pool.withPoolTitle")}>{t("pool.withPool")}</th><th /></tr></thead>
                <tbody>
                  {d.suggestions.map((s) => (
                    <tr key={s.alpha} className="cursor-pointer" onClick={() => onOpen(s.alpha)}>
                      <td><b>{s.alpha}</b></td>
                      <td className={`num r ${tone(s.sharpe)}`}>{num(s.sharpe)}</td>
                      <td className={`num r ${tone(s.total_return)}`}>{pct(s.total_return)}</td>
                      <td className="num r">{num(s.max_corr)}</td>
                      <td className="num r">{num(s.mean_abs_corr)}</td>
                      <td className="num r">{num(s.pool_corr)}</td>
                      <td className="r" onClick={(e) => e.stopPropagation()}><button className="chip on" onClick={() => onPool([...pool, s.alpha])}>{t("shared.add")}</button></td>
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
