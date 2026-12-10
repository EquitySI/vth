import { HintButton, MetricStrip, Stack, Text, type Column } from "../../design/primitives";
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

/** The line of one result in a card or a row. */
export function ResultLine({ label, metrics, quiet }: { label: string; metrics: Metrics; quiet?: boolean | undefined }) {
  return <MetricStrip label={label} items={fiveMetrics(metrics)} plain size="sm" quiet={quiet} />;
}
