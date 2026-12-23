import { CellText, HintButton, MetricsLine, Stack, Text, type Column, type DataColumn } from "../../design/primitives";
import { EMPTY } from "../shared/format";
import { signTone } from "./format";
import { FIVE_HINTS, FIVE_LABELS, fiveMetrics, fiveTexts, missingReason, numberIn, type FiveKey, type Metrics } from "./metrics";

// The metrics line in a table of results: on the PC five columns with the five names, each header explaining
// itself; in a list of cards one line per card that scrolls sideways (Spec 16 section 17.5).

const COLUMNS: readonly { key: string; five: FiveKey }[] = [
  { key: "total_return", five: "return" },
  { key: "sharpe_ratio", five: "sharpe" },
  { key: "max_drawdown", five: "drawdown" },
  { key: "cost", five: "cost" },
  { key: "win_rate", five: "win" },
];

/** A figure of a table cell; a dash with a known reason tells it on hover, focus and tap. */
function Figure({ metrics, five }: { metrics: Metrics; five: FiveKey }) {
  const texts = fiveTexts(metrics);
  const text = five === "cost" ? texts.cost.join(" / ") : texts[five];
  const reason = missingReason(five, metrics);
  if (reason !== undefined) {
    return (
      <HintButton lines={[reason]}>
        <Text variant="number" tone="muted">{five === "cost" ? text : EMPTY}</Text>
      </HintButton>
    );
  }
  return (
    <Text
      variant="number"
      nowrap
      tone={five === "return" ? signTone(numberIn(metrics, "total_return")) : "default"}
      weight={five === "return" ? "medium" : "regular"}
    >
      {text}
    </Text>
  );
}

/** The five columns. `of` gives a row's metrics, null for a row with no result. With `second`, each cell holds a
 * second line under the first, so a row reads as two lines of figures (a train line and a test line). */
export function metricColumns<T>(
  of: (row: T) => Metrics,
  options: { sortable?: readonly string[]; second?: (row: T) => Metrics } = {},
): Column<T>[] {
  const { second } = options;
  return COLUMNS.map(({ key, five }, index) => ({
    key,
    header: FIVE_LABELS[index] ?? key,
    hint: FIVE_HINTS[index],
    align: "end" as const,
    sortable: options.sortable?.includes(key) ?? false,
    cell: (row: T) =>
      second ? (
        <Stack gap={1} align="end">
          <Figure metrics={of(row)} five={five} />
          <Figure metrics={second(row)} five={five} />
        </Stack>
      ) : (
        <Figure metrics={of(row)} five={five} />
      ),
  }));
}

/** The line of one result in a card or a row: the five on one line, or two short ones. */
export function ResultLine({ label, metrics }: { label: string; metrics: Metrics; quiet?: boolean | undefined }) {
  return <MetricsLine label={label} items={fiveMetrics(metrics)} />;
}

/** The widths of the five columns of every list that shows them, so lists stacked on one another line up. */
export const FIVE_WIDTHS: Record<string, number> = { total_return: 84, sharpe_ratio: 72, max_drawdown: 72, cost: 136, win_rate: 116 };
const FIVE_PRIORITY: Record<string, 1 | 2> = { total_return: 1, sharpe_ratio: 1, max_drawdown: 1, cost: 2, win_rate: 2 };

/** The five columns of the dense table (UX-05): Return, Sharpe, MDD, Fee rate / Turnover, Win rate, always in this
 * order and at these widths; each header says what its figure is, and a dash says why on hover. */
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
      const sign = signTone(numberIn(metrics, "total_return"));
      return (
        <CellText number tone={missing ? "muted" : five === "return" && (sign === "success" || sign === "danger") ? sign : undefined} strong={five === "return" && !missing}>
          {metrics == null ? EMPTY : five === "cost" || !missing ? text : EMPTY}
        </CellText>
      );
    },
  }));
}
