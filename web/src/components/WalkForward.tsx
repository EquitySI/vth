import { useMemo } from "react";
import { useI18n } from "../lib/i18n";
import { Chart } from "./Chart";

/** The walk-forward options of `vth optimize` (Spec 12 section 3.2). */
export interface WalkForwardBody {
  mode: "rolling" | "expanding";
  window_bars: number;
  step_bars: number;
  embargo_bars: number;
}

export interface WalkForm extends WalkForwardBody {
  enabled: boolean;
}

export const WALK_DEFAULT: WalkForm = { enabled: false, mode: "rolling", window_bars: 500, step_bars: 100, embargo_bars: 0 };

/** The walk-forward options to send, or `undefined` for a single train/test split. */
export function walkBody(form: WalkForm): WalkForwardBody | undefined {
  if (!form.enabled) return undefined;
  const { mode, window_bars, step_bars, embargo_bars } = form;
  return { mode, window_bars, step_bars, embargo_bars };
}

/** A problem of the form the server would refuse, or `null`. */
export function walkProblem(form: WalkForm): string | null {
  if (!form.enabled) return null;
  const whole = (n: number) => Number.isInteger(n);
  if (!whole(form.window_bars) || form.window_bars < 10) return "window_bars";
  if (!whole(form.step_bars) || form.step_bars < 10) return "step_bars";
  if (!whole(form.embargo_bars) || form.embargo_bars < 0) return "embargo_bars";
  return null;
}

export function WalkForwardFields({ value, onChange }: { value: WalkForm; onChange: (v: WalkForm) => void }) {
  const { t } = useI18n();
  const set = (patch: Partial<WalkForm>) => onChange({ ...value, ...patch });
  const num = (key: "window_bars" | "step_bars" | "embargo_bars", label: string, min: number, hint: string) => (
    <label className="block text-sm">
      <span className="mb-0.5 block text-xs text-muted">{label}</span>
      <input className="input" type="number" min={min} step={1} title={hint} value={value[key]} onChange={(e) => set({ [key]: Number(e.target.value) })} />
    </label>
  );
  return (
    <div className="space-y-2">
      <label className="block text-sm">
        <span className="mb-0.5 block text-xs text-muted">{t("optimize.validation")}</span>
        <select className="input" value={value.enabled ? "walk" : "split"} onChange={(e) => set({ enabled: e.target.value === "walk" })}>
          <option value="split">{t("optimize.singleSplit")}</option>
          <option value="walk">{t("optimize.walkForward")}</option>
        </select>
      </label>
      {value.enabled && (
        <>
          <label className="block text-sm">
            <span className="mb-0.5 block text-xs text-muted">{t("optimize.walkMode")}</span>
            <select className="input" value={value.mode} onChange={(e) => set({ mode: e.target.value as WalkForm["mode"] })}>
              <option value="rolling">{t("optimize.walkRolling")}</option>
              <option value="expanding">{t("optimize.walkExpanding")}</option>
            </select>
          </label>
          <div className="grid grid-cols-3 gap-2">
            {num("window_bars", t("optimize.windowBars"), 10, t("optimize.windowBarsHint"))}
            {num("step_bars", t("optimize.stepBars"), 10, t("optimize.stepBarsHint"))}
            {num("embargo_bars", t("optimize.embargoBars"), 0, t("optimize.embargoBarsHint"))}
          </div>
          <div className="text-xs text-muted">{t("optimize.walkHint")}</div>
        </>
      )}
    </div>
  );
}

export interface Fold {
  fold: number;
  train_start: string;
  train_end: string;
  test_start: string;
  test_end: string;
  params: Record<string, unknown> | null;
  train: number | null;
  test: number | null;
  error?: string | null;
}

export interface WalkSummary {
  mode: string;
  window_bars: number;
  step_bars: number;
  embargo_bars: number;
  folds: Fold[];
  stability_score: number | null;
  rank_stability: number | null;
  oos_total_return: number | null;
  oos_max_drawdown: number | null;
  positive_test_folds: number;
}

/** The walk-forward part of an optimization summary, when the run has one. */
export function walkOf(metrics: Record<string, unknown> | null | undefined): WalkSummary | null {
  const walk = metrics?.walk_forward as WalkSummary | undefined;
  return walk && Array.isArray(walk.folds) ? walk : null;
}

const num = (v: number | null | undefined, na: string, digits = 3) => (typeof v === "number" ? v.toFixed(digits) : na);
const pct = (v: number | null | undefined, na: string) => (typeof v === "number" ? `${(v * 100).toFixed(1)}%` : na);
const day = (iso: string) => iso.slice(0, 16).replace("T", " ");
export const paramsText = (p: Record<string, unknown> | null) => (p ? Object.entries(p).map(([k, v]) => `${k}=${String(v)}`).join("  ") : "");

/** Folds, the stability of the choice and its objective per fold in and out of sample. */
export function WalkForwardPanel({ walk, objective }: { walk: WalkSummary; objective: string }) {
  const { t } = useI18n();
  const na = t("shared.na");
  const lines = useMemo(() => {
    const times = walk.folds.map((f) => f.test_start);
    return [
      { name: t("optimize.colTrain"), color: "#4c8dff", times, values: walk.folds.map((f) => f.train) },
      { name: t("optimize.colTest"), color: "#f5b84b", times, values: walk.folds.map((f) => f.test) },
    ];
  }, [walk, t]);
  const tiles: [string, string][] = [
    [t("optimize.walkFolds"), String(walk.folds.length)],
    [t("optimize.walkStability"), walk.stability_score == null ? na : `${(walk.stability_score * 100).toFixed(0)}%`],
    [t("optimize.walkRankStability"), num(walk.rank_stability, na, 2)],
    [t("optimize.walkOosReturn"), pct(walk.oos_total_return, na)],
    [t("optimize.walkOosDrawdown"), pct(walk.oos_max_drawdown, na)],
    [t("optimize.walkPositiveFolds"), `${walk.positive_test_folds}/${walk.folds.length}`],
  ];
  return (
    <div className="card space-y-3 p-4" data-testid="walk-forward">
      <div className="text-sm font-medium">
        {t("optimize.walkHead", { mode: walk.mode, window: walk.window_bars, step: walk.step_bars, embargo: walk.embargo_bars, objective })}
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-6">
        {tiles.map(([label, value]) => (
          <div key={label} className="rounded-md bg-panel2 px-3 py-2"><div className="text-xs text-muted">{label}</div><div className="text-lg font-semibold">{value}</div></div>
        ))}
      </div>
      <div>
        <div className="mb-1 text-xs text-muted">{t("optimize.walkChart", { objective })}</div>
        <Chart lines={lines} height={200} />
      </div>
      <div className="max-h-[24rem] overflow-auto">
        <table className="grid">
          <thead>
            <tr><th>{t("optimize.walkFold")}</th><th>{t("optimize.walkTrainPeriod")}</th><th>{t("optimize.walkTestPeriod")}</th><th>{t("optimize.colParams")}</th><th>{t("optimize.colTrain")}</th><th>{t("optimize.colTest")}</th></tr>
          </thead>
          <tbody>
            {walk.folds.map((f) => (
              <tr key={f.fold} className={f.params ? "" : "opacity-50"}>
                <td>{f.fold}</td>
                <td className="text-xs">{day(f.train_start)} – {day(f.train_end)}</td>
                <td className="text-xs">{day(f.test_start)} – {day(f.test_end)}</td>
                <td className="font-mono text-xs" title={f.error ?? undefined}>{f.params ? paramsText(f.params) : t("optimize.walkNoChoice")}</td>
                <td>{num(f.train, na)}</td>
                <td className={f.test != null && f.test < 0 ? "text-bad" : ""}>{num(f.test, na)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
