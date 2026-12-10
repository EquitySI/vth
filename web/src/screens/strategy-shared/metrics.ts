import type { MetricsBlock } from "../../design/contract/strategies";
import type { BlockRow, Metric } from "../../design/primitives";
import { fiveMetrics } from "../runs/metrics";
import { formatPercent } from "../shared/format";

// A MetricsBlock of a fit as the screens write it: the metrics line of Spec 16 section 17.5 (`fiveMetrics`,
// for MetricStrip), and the blocks side by side with the figures the line does not have.

/** The standalone or out-of-sample metrics line. */
export const metricLine = (block: MetricsBlock): Metric[] => fiveMetrics({ ...block });

/** One row a figure, one value a block, in the order the blocks are given. */
export function blockRows(blocks: readonly MetricsBlock[]): BlockRow[] {
  const lines = blocks.map(metricLine);
  // The five of the line first, in its order, its words and its definitions; the win rate carries the round trips.
  const line: BlockRow[] = (lines[0] ?? []).map((metric, at) => ({
    label: metric.label,
    hint: metric.hint,
    values: lines.map((entry) => entry[at]?.value ?? "-"),
    tones: lines.map((entry) => (at === 0 || at === 2 ? entry[at]?.tone : undefined)),
  }));
  return [
    ...line,
    { label: "Volatility a year", values: blocks.map((block) => formatPercent(block.annual_volatility)) },
    { label: "Cost drag", values: blocks.map((block) => formatPercent(block.cost_drag)) },
  ];
}
