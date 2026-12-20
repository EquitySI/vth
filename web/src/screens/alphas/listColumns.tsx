import { CellText, type DataColumn } from "../../design/primitives";
import { signTone } from "../runs/format";
import { FIVE_HINTS, FIVE_LABELS, fiveTexts, missingReason, numberIn, type FiveKey, type Metrics } from "../runs/metrics";
import { EMPTY } from "../shared/format";

// The five columns of a dense list (Alphas, Strategies): Return, Sharpe, MDD, Fee rate / Turnover, Win rate, always in
// this order and at these widths, so lists stacked on one another line up. Each header says what its figure is, and a
// dash says why on hover.

const COLUMNS: readonly { key: string; five: FiveKey }[] = [
  { key: "total_return", five: "return" },
  { key: "sharpe_ratio", five: "sharpe" },
  { key: "max_drawdown", five: "drawdown" },
  { key: "cost", five: "cost" },
  { key: "win_rate", five: "win" },
];

export const FIVE_WIDTHS: Readonly<Record<string, number>> = { total_return: 84, sharpe_ratio: 72, max_drawdown: 72, cost: 136, win_rate: 116 };
const FIVE_PRIORITY: Readonly<Record<string, 1 | 2>> = { total_return: 1, sharpe_ratio: 1, max_drawdown: 1, cost: 2, win_rate: 2 };

function toneOf(value: number | null): "success" | "danger" | undefined {
  const named = signTone(value);
  return named === "success" || named === "danger" ? named : undefined;
}

export function listMetricColumns<T>(of: (row: T) => Metrics, options: { sortable?: readonly string[] } = {}): DataColumn<T>[] {
  return COLUMNS.map(({ key, five }, index) => ({
    id: key,
    label: FIVE_LABELS[index] ?? key,
    hint: FIVE_HINTS[index],
    align: "end" as const,
    priority: FIVE_PRIORITY[key] ?? 2,
    width: FIVE_WIDTHS[key] ?? 80,
    sortable: options.sortable?.includes(key) ?? false,
    title: (row: T) => missingReason(five, of(row)) ?? undefined,
    render: (row: T) => {
      const metrics = of(row);
      const texts = fiveTexts(metrics);
      const text = five === "cost" ? texts.cost.join(" / ") : texts[five];
      const missing = metrics == null || missingReason(five, metrics) !== undefined;
      return (
        <CellText number tone={missing ? "muted" : five === "return" ? toneOf(numberIn(metrics, "total_return")) : undefined} strong={five === "return" && !missing}>
          {metrics == null ? EMPTY : five === "cost" || !missing ? text : EMPTY}
        </CellText>
      );
    },
  }));
}
