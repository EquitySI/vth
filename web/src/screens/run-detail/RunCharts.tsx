import type { RunReturns } from "../../api/research";
import { StackedChart, type StackedPanel, type StackedPoint } from "../../design/primitives";
import { formatDate, formatMonth, formatPercent } from "../shared/format";

// The three curves of a run on one time axis, one point a trading day: how much the run has gained since it started,
// how far it is under its highest close, and what each day returned. All three are read from `runs series --what
// returns` (the engine's day bucketing of the stored equity table, in the profile's time zone); nothing is thinned.

export interface RunChartsProps {
  /** What the picture is of: "Run r_67341871". */
  name: string;
  returns: RunReturns;
  /** The point shown before anyone points at the chart, as a share along the period (a test, the gallery). */
  point?: number | undefined;
  /** The chart has the keyboard focus from the start. */
  focused?: boolean | undefined;
}

const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "12 Feb": a tick of an axis that spans less than a year. */
export function formatDayTick(ms: number): string {
  const date = new Date(ms);
  return `${date.getUTCDate()} ${MONTH_NAMES[date.getUTCMonth()] ?? ""}`;
}

/** A share on an axis: a whole percent when the labels are far apart, a decimal or two when they are close. */
function axisPercent(value: number, step: number): string {
  const decimals = step * 100 >= 1 ? 0 : step * 100 >= 0.1 ? 1 : 2;
  return formatPercent(value, { decimals });
}

/** The trading days as points of the axis: each date at its start, in UTC. */
export function dayPoints(returns: Pick<RunReturns, "date">): StackedPoint[] {
  return returns.date.map((day) => ({ t: Date.parse(`${day}T00:00:00Z`) }));
}

/** The gain since the start, as a share of the initial cash: 0.124 is +12.4 %. */
export function cumulativeOf(returns: Pick<RunReturns, "equity" | "initial_cash">): number[] {
  const start = returns.initial_cash;
  return returns.equity.map((value) => (start > 0 ? value / start - 1 : 0));
}

/** How far each day's close is under the highest close before it (the initial cash counts as the first high): 0 or less. */
export function drawdownOf(returns: Pick<RunReturns, "equity" | "initial_cash">): number[] {
  let high = returns.initial_cash;
  return returns.equity.map((value) => {
    high = Math.max(high, value);
    return high > 0 ? value / high - 1 : 0;
  });
}

export function RunCharts({ name, returns, point, focused }: RunChartsProps) {
  const first = returns.date[0];
  const last = returns.date[returns.date.length - 1];
  if (!first || !last) {
    return null;
  }
  const cumulative = cumulativeOf(returns);
  const under = drawdownOf(returns);
  const lowest = Math.min(0, ...under);
  const span = `from ${formatDate(first)} to ${formatDate(last)}`;
  const panels: StackedPanel[] = [
    {
      id: "cumulative",
      title: "Cumulative return",
      kind: "line",
      color: "s1",
      values: cumulative,
      format: (value) => formatPercent(value, { sign: true, decimals: 1 }),
      axisFormat: axisPercent,
      summary: `Cumulative return ${span}, ends at ${formatPercent(cumulative[cumulative.length - 1], { sign: true, decimals: 1 })}`,
      size: "tall",
    },
    {
      id: "drawdown",
      title: "Drawdown",
      kind: "area",
      color: "bad",
      values: under,
      format: (value) => formatPercent(value, { decimals: 1 }),
      axisFormat: axisPercent,
      summary: `Drawdown at each day's close ${span}, from 0 down to ${formatPercent(lowest, { decimals: 1 })}`,
    },
    {
      id: "daily",
      title: "Daily return",
      kind: "bars",
      values: returns.return,
      format: (value) => formatPercent(value, { sign: true, decimals: 2 }),
      axisFormat: axisPercent,
      summary: `Daily return ${span}, one bar for each trading day in ${returns.timezone}`,
    },
  ];
  const longer = Date.parse(last) - Date.parse(first) > 366 * 86_400_000;
  return <StackedChart name={name} points={dayPoints(returns)} panels={panels} xFormat={longer ? formatMonth : formatDayTick} defaultPoint={point} focused={focused} />;
}
