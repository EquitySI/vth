import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import type { Schemas } from "../../api/client";
import { errorText } from "../../api/client";
import { type PoolPortfolio, type WeightMethod, weightedPool } from "../../api/commands";
import { colorOf, DASH, num, pct, tone } from "../../lib/format";
import { useI18n } from "../../lib/i18n";
import { Chart, type Line } from "../Chart";
import { Empty, Loading, Stat } from "../ui";

/** What the weighted pool takes from a pool that was read: the alphas, the dates and the curves of each. */
type Base = Pick<Schemas["PoolResult"], "alphas" | "dates" | "curves">;
const GREY = "#8c96a8";

/** A weight as typed: a finite number above zero, or null. */
export function parseWeight(text: string): number | null {
  const v = Number(text.trim().replace(",", "."));
  return text.trim() !== "" && Number.isFinite(v) && v > 0 ? v : null;
}

function RiskTable({ port }: { port: PoolPortfolio }) {
  const { t } = useI18n();
  const s = port.stats;
  const period = (a: string | null, b: string | null) => (a ? `${a} → ${b ?? ""}` : DASH);
  return (
    <section className="card overflow-x-auto">
      <h3 className="px-4 pt-3 font-semibold">{t("combiner.risk")}</h3>
      <table className="grid">
        <thead>
          <tr>
            <th>{t("shared.alpha")}</th><th className="r">{t("combiner.weight")}</th><th className="r">{t("pool.statDays")}</th><th>{t("shared.period")}</th>
            <th className="r">{t("shared.return")}</th><th className="r">{t("shared.sharpe")}</th><th className="r">{t("combiner.vol")}</th><th className="r">{t("pool.statMaxDd")}</th>
          </tr>
        </thead>
        <tbody>
          <tr className="sel">
            <td><b><i className="swatch" style={{ background: GREY }} />{t("combiner.combined")}</b></td>
            <td className="num r">100%</td><td className="num r">{s.days}</td><td className="mono text-xs text-muted">{period(s.start, s.end)}</td>
            <td className={`num r ${tone(s.total_return)}`}>{pct(s.total_return)}</td><td className={`num r ${tone(s.sharpe)}`}>{num(s.sharpe)}</td>
            <td className="num r">{pct(s.vol, 1, false)}</td><td className="num r">{pct(s.mdd, 1, false)}</td>
          </tr>
          {port.table.map((r, i) => (
            <tr key={r.alpha}>
              <td><i className="swatch" style={{ background: colorOf(i) }} />{r.alpha}</td>
              <td className="num r">{pct(r.weight, 1, false)}</td><td className="num r">{r.days}</td><td className="mono text-xs text-muted">{period(r.start, r.end)}</td>
              <td className={`num r ${tone(r.total_return)}`}>{pct(r.total_return)}</td><td className={`num r ${tone(r.sharpe)}`}>{num(r.sharpe)}</td>
              <td className="num r">{pct(r.vol, 1, false)}</td><td className="num r">{pct(r.mdd, 1, false)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

/** The weighted pool: a weight editor (equal, Inverse Vol preset, custom), the combined curve against
 *  each alpha, its drawdown and a risk table. Research output only: nothing here trades. */
export function Combiner({ base }: { base: Base }) {
  const { t } = useI18n();
  const alphas = base.alphas;
  const [method, setMethod] = useState<WeightMethod>("equal");
  const [applied, setApplied] = useState<Record<string, number>>({});
  const [draft, setDraft] = useState<Record<string, string>>({});
  const key = alphas.join(",");
  const q = useQuery({
    queryKey: ["pool-weights", key, method, method === "custom" ? JSON.stringify(applied) : ""],
    enabled: alphas.length >= 2,
    retry: false,
    queryFn: () => weightedPool(alphas, method, method === "custom" ? applied : undefined),
  });
  const port = q.data?.portfolio;
  // the editor shows the weights the server used, so a preset can be adjusted by hand
  useEffect(() => {
    if (port && port.method !== "custom") setDraft(Object.fromEntries(Object.entries(port.weights).map(([a, w]) => [a, (w * 100).toFixed(1)])));
  }, [port]);
  const parsed = alphas.map((a) => parseWeight(draft[a] ?? ""));
  const valid = parsed.every((v) => v != null);
  const apply = () => {
    if (!valid) return;
    setApplied(Object.fromEntries(alphas.map((a, i) => [a, parsed[i]!])));
    setMethod("custom");
  };
  const lines: Line[] = useMemo(() => {
    if (!port) return [];
    const at = (d: string) => `${d}T00:00:00Z`;
    return [
      ...alphas.map((a, i): Line => ({ name: `${i + 1}`, color: colorOf(i), times: base.dates.map(at), values: base.curves[a] ?? [], width: 1 })),
      { name: t("combiner.combined"), color: GREY, times: port.dates.map(at), values: port.equity, width: 3 },
    ];
  }, [port, base, alphas, t]);
  const drawdown: Line[] = port ? [{ name: t("combiner.drawdown"), color: "#d9534f", times: port.dates.map((d) => `${d}T00:00:00Z`), values: port.drawdown, area: true }] : [];

  if (alphas.length < 2) return <Empty>{t("combiner.needTwo")}</Empty>;
  const div = port?.diversification;
  const perDay = port ? `${Math.min(...port.alphas_per_day)}–${Math.max(...port.alphas_per_day)}` : "";
  return (
    <div className="flex flex-col gap-4" data-testid="combiner">
      <section className="card p-4">
        <h3 className="mb-2 font-semibold">{t("combiner.title")}</h3>
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("combiner.method")}>
          <button className={`chip max-w-full whitespace-normal ${method === "equal" ? "on" : ""}`} onClick={() => setMethod("equal")}>{t("combiner.equal")}</button>
          <button className={`chip max-w-full whitespace-normal ${method === "inverse-vol" ? "on" : ""}`} onClick={() => setMethod("inverse-vol")}>{t("combiner.inverseVol")}</button>
          <button className={`chip max-w-full whitespace-normal ${method === "custom" ? "on" : ""}`} disabled={!valid} onClick={apply}>{t("combiner.applyCustom")}</button>
        </div>
        <div className="mt-3 flex flex-wrap gap-3">
          {alphas.map((a, i) => (
            <label key={a} className="flex min-w-0 max-w-full flex-wrap items-center gap-1.5 text-sm">
              <i className="swatch" style={{ background: colorOf(i) }} />
              <span className="min-w-0 max-w-32 truncate" title={a}>{a}</span>
              <input
                className="input !w-20"
                inputMode="decimal"
                aria-label={t("combiner.weightOf", { name: a })}
                aria-invalid={parsed[i] == null}
                value={draft[a] ?? ""}
                onChange={(e) => setDraft({ ...draft, [a]: e.target.value })}
              />
            </label>
          ))}
        </div>
        <p className="mt-2 text-xs text-faint">{valid || !Object.keys(draft).length ? t("combiner.editorHelp") : <span className="text-bad">{t("combiner.badWeight")}</span>}</p>
      </section>
      {q.isError && <pre className="whitespace-pre-wrap text-bad">{errorText(q.error)}</pre>}
      {q.isLoading && <Loading label={t("combiner.reading")} />}
      {port && div && (
        <>
          {port.in_sample && <div className="card border-warn p-3 text-warn">{t("combiner.inSample")}</div>}
          <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-6">
            <Stat label={t("combiner.statSharpe")} tone={(port.stats.sharpe ?? 0) >= 1 ? "up" : "flat"}>{num(port.stats.sharpe)}</Stat>
            <Stat label={t("pool.statTotal")} tone={tone(port.stats.total_return)}>{pct(port.stats.total_return)}</Stat>
            <Stat label={t("pool.statMaxDd")} tone="down">{pct(port.stats.mdd, 1, false)}</Stat>
            <Stat label={t("combiner.vol")}>{pct(port.stats.vol, 1, false)}</Stat>
            <Stat label={t("combiner.divRatio")}><span title={div.reason ?? t("combiner.divTitle", { days: div.days, n: div.alphas })}>{div.ratio == null ? DASH : num(div.ratio)}</span></Stat>
            <Stat label={t("combiner.alphasPerDay")}>{perDay}</Stat>
          </div>
          <p className="text-xs text-muted">
            {div.ratio == null ? t("combiner.divNone", { reason: div.reason ?? "" }) : t("combiner.divTitle", { days: div.days, n: div.alphas })}{" "}
            {t("combiner.rule", { days: port.stats.days, overlap: port.stats.overlap_days })}
          </p>
          <div className="grid gap-4 xl:grid-cols-2">
            <section className="card p-4">
              <h3 className="mb-3 font-semibold">{t("combiner.versus")}</h3>
              <Chart lines={lines} height={300} percent />
            </section>
            <section className="card p-4">
              <h3 className="mb-3 font-semibold">{t("combiner.drawdown")}</h3>
              <Chart lines={drawdown} height={300} percent />
            </section>
          </div>
          <RiskTable port={port} />
          <ul className="list-disc pl-5 text-xs text-faint">
            <li>{t("combiner.noteCorr")}</li>
            <li>{t("combiner.noteCurves")}</li>
            <li>{t("combiner.noteTurnover")}</li>
          </ul>
        </>
      )}
    </div>
  );
}
