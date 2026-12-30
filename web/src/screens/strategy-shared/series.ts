import type { ReturnsCombined } from "../../api/strategies";
import { ApiError } from "../../design/contract/common";
import type { ContributionPoint, EquityPoint, StrategyFit, StrategySeries } from "../../design/contract/strategies";
import type { StrategiesClient } from "./client";
import { LINE_DASHES, type ChartSeries, type SeriesColor } from "../../design/primitives";
import { plural } from "../shared/format";
import { dayText } from "./words";

// The series of a fit as the charts draw them (Spec 16 section 18.37): equity against equal weight, drawdown,
// each member's weight over the folds and its cumulative contribution with the residual.

/** The four series of a run, loaded together. */
export async function loadSeries(api: StrategiesClient, run: string, signal?: AbortSignal): Promise<StrategySeries> {
  const [equity, equal_weight, weights, contributions] = await Promise.all([
    api.series(run, "equity", { maxPoints: 600 }, signal),
    api.series(run, "equal_weight", { maxPoints: 600 }, signal),
    api.series(run, "weights", undefined, signal),
    api.series(run, "contributions", { maxPoints: 600 }, signal),
  ]);
  return { equity, equal_weight, weights, contributions };
}

/** The two series a look at the holdout stores on its own run; an empty one was not stored. */
export type HoldoutSeries = Pick<StrategySeries, "equity" | "equal_weight">;

/** `runs series` answers `ALPHA_NOT_FOUND` for a run without the table; any other failure is a failed read. */
const orNone = (error: unknown): EquityPoint[] => {
  if (error instanceof ApiError && error.view.code === "ALPHA_NOT_FOUND") {
    return [];
  }
  throw error;
};

export async function loadHoldoutSeries(api: StrategiesClient, run: string, signal?: AbortSignal): Promise<HoldoutSeries> {
  const [equity, equal_weight] = await Promise.all([
    api.series(run, "equity", { maxPoints: 600 }, signal).catch(orNone),
    api.series(run, "equal_weight", { maxPoints: 600 }, signal).catch(orNone),
  ]);
  return { equity, equal_weight };
}

/** The holdout's equity, with the equal-weight line when the look stored one. */
export function holdoutLines({ equity, equal_weight }: HoldoutSeries): ChartSeries[] {
  const points = (from: readonly EquityPoint[]) => from.map((point) => ({ t: time(point.t), v: point.equity }));
  return [
    { id: "holdout", label: "Holdout", color: "s1", points: points(equity) },
    ...(equal_weight.length > 0 ? [{ id: "equal_weight", label: "Equal weight", color: "s2" as const, dash: "dash" as const, points: points(equal_weight) }] : []),
  ];
}

/** The lines of a combined Returns view: its growth beside equal weight, and its drawdown. */
export function combinedLines({ dates, equity, equal_weight, drawdown }: ReturnsCombined["series"]): { equity: ChartSeries[]; drawdown: ChartSeries[] } {
  const points = (values: readonly number[]) => dates.map((day, at) => ({ t: time(day), v: values[at] ?? null }));
  return {
    equity: [
      { id: "combined", label: "Combined", color: "s1", points: points(equity) },
      { id: "equal_weight", label: "Equal weight", color: "s2", dash: "dash", points: points(equal_weight) },
    ],
    drawdown: [{ id: "combined", label: "Combined", color: "s1", points: points(drawdown) }],
  };
}

const MEMBER_COLORS: readonly SeriesColor[] = ["s1", "s2", "s3", "s4", "s5"];
/** Members drawn by name; the rest are one line. */
export const NAMED_LINES = MEMBER_COLORS.length;
export const RESIDUAL_LABEL = "Netting, costs and limits";

export const time = (iso: string) => Date.parse(iso.length === 10 ? `${iso}T00:00:00Z` : iso);

export function equitySeries(series: StrategySeries): ChartSeries[] {
  const line = (points: readonly EquityPoint[], key: "equity" | "drawdown") => points.map((point) => ({ t: time(point.t), v: point[key] }));
  return [
    { id: "equity", label: "Out of sample", color: "s1", points: line(series.equity, "equity") },
    { id: "equal_weight", label: "Equal weight", color: "s2", dash: "dash", points: line(series.equal_weight, "equity") },
  ];
}

export function drawdownSeries(series: StrategySeries): ChartSeries[] {
  return [
    { id: "equity", label: "Out of sample", color: "s1", points: series.equity.map((p) => ({ t: time(p.t), v: p.drawdown })) },
    { id: "equal_weight", label: "Equal weight", color: "s2", dash: "dash", points: series.equal_weight.map((p) => ({ t: time(p.t), v: p.drawdown })) },
  ];
}

/** The point's days, a bucket's first and last and its bars, and the fold that starts in it. */
export function pointLabels(points: readonly EquityPoint[], folds: StrategyFit["folds"]): (t: number) => string {
  const byTime = new Map(points.map((point) => [time(point.t), point]));
  return (t) => {
    const point = byTime.get(t);
    const from = new Date(t).toISOString().slice(0, 10);
    const last = point?.t_last?.slice(0, 10) ?? from;
    const days = point?.bars ? `${dayText(from)} to ${dayText(last)}, ${plural(point.bars, "bar")}` : dayText(from);
    const fold = folds.find((entry) => entry.test.start >= from && entry.test.start <= last);
    return fold ? `${days}, fold ${fold.fold + 1} starts` : days;
  };
}

export const foldStarts = (folds: readonly { test: { start: string } }[]) => folds.map((fold) => time(fold.test.start));

/** How each member is drawn, the same on both member charts: the same colour and pattern, and past
 * `NAMED_LINES` + 1 members, the five with the largest next weight by name and the others as one line. */
export function memberLines(series: StrategySeries, fit: StrategyFit): { named: Map<string, Pick<ChartSeries, "color" | "dash">>; others: string[] } {
  const members = fit.members.map((member) => member.alpha);
  const past = [...new Set(series.weights.map((row) => row.member))].filter((name) => !members.includes(name));
  let names = [...members.sort(), ...past.sort()];
  let others: string[] = [];
  if (names.length > NAMED_LINES + 1) {
    const latest = (name: string) => fit.next?.members.find((member) => member.alpha === name)?.weight ?? 0;
    const ranked = [...names].sort((a, b) => latest(b) - latest(a) || a.localeCompare(b));
    names = ranked.slice(0, NAMED_LINES).sort();
    others = ranked.slice(NAMED_LINES);
  }
  const lineOf = (at: number): Pick<ChartSeries, "color" | "dash"> => ({ color: MEMBER_COLORS[at] ?? "s6", dash: LINE_DASHES[at % LINE_DASHES.length] ?? "solid" });
  return { named: new Map(names.map((name, at) => [name, lineOf(at)])), others };
}

const othersLine = (count: number) => ({ id: "others", label: `${plural(count, "other member")}, together`, color: "s6" as const, dash: "fine" as const });

/** Each member's traded weight, held from its fold's first day to the fold's last. */
export function weightSeries(series: StrategySeries, fit: StrategyFit): ChartSeries[] {
  const rows = new Map(series.weights.map((row) => [`${row.fold} ${row.member}`, row.weight]));
  const { named, others } = memberLines(series, fit);
  const steps = (weight: (fold: number) => number) =>
    fit.folds.flatMap((fold) => {
      const v = weight(fold.fold);
      return [
        { t: time(fold.test.start), v },
        { t: time(fold.test.end), v },
      ];
    });
  const lines: ChartSeries[] = [...named].map(([name, style]) => ({ id: name, label: name, ...style, points: steps((fold) => rows.get(`${fold} ${name}`) ?? 0) }));
  if (others.length > 0) {
    lines.push({ ...othersLine(others.length), points: steps((fold) => others.reduce((sum, name) => sum + (rows.get(`${fold} ${name}`) ?? 0), 0)) });
  }
  return lines;
}

/** Each member's cumulative contribution, and what netting, costs and limits took or gave. */
export function contributionSeries(series: StrategySeries, fit: StrategyFit): ChartSeries[] {
  const points: readonly ContributionPoint[] = series.contributions;
  const last = points.at(-1);
  if (!last) {
    return [];
  }
  const { named } = memberLines(series, fit);
  const names = Object.keys(last.members);
  const others = names.filter((name) => !named.has(name));
  const line = (value: (point: ContributionPoint) => number) => points.map((point) => ({ t: time(point.t), v: value(point) }));
  const lines: ChartSeries[] = [...named]
    .filter(([name]) => names.includes(name))
    .map(([name, style]) => ({ id: name, label: name, ...style, points: line((point) => point.members[name] ?? 0) }));
  if (others.length > 0) {
    lines.push({ ...othersLine(others.length), points: line((p) => others.reduce((sum, name) => sum + (p.members[name] ?? 0), 0)) });
  }
  lines.push({ id: "residual", label: RESIDUAL_LABEL, color: "muted", dash: "dot", points: line((point) => point.residual) });
  return lines;
}
