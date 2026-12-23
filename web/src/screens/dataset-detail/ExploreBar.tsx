import type { Option } from "../../design/primitives";
import type { Period } from "../../design/contract/researchHome";
import { Badge, MultiSelect, PeriodPicker, QUICK_PERIODS, Segmented, Stack, Text, addDays } from "../../design/primitives";
import type { View } from "./address";

// The toolbar over the three views of a dataset (PC), the same for each: the view (Table, Chart, SQL) switches in place,
// the symbols are a keep-open multi-select, the period is two days, the bar size is the dataset's own, and the result
// count says what the view holds. SQL reads the whole dataset: the symbols and the days are for the other two views.

export interface ExploreBarProps {
  view: View;
  onView: (view: View) => void;
  /** Every symbol of the dataset. */
  symbols: readonly string[];
  /** The picked ones; [] is every symbol. */
  shown: readonly string[];
  onSymbols: (symbols: string[]) => void;
  /** The days of the address (`?from=&to=`); null is from the first bar, to the last. */
  from: string | null;
  to: string | null;
  /** The days of the dataset's first and last bar: the range cannot reach outside them. */
  first: string | null;
  last: string | null;
  onPeriod: (from: string | null, to: string | null) => void;
  /** The dataset's bar size: "1d". */
  bar: string | null;
  /** What the view holds, in words: "8,736 rows". */
  count: string | null;
}

/** The period the picker shows for the days of the address: a quick range when the days are exactly the last N days of the
 * dataset (its last bar stands for today), all time when there are none, else a custom range. */
export function periodOfDays(from: string | null, to: string | null, first: string, last: string): Period {
  if (from === null && to === null) {
    return { kind: "quick", id: "all" };
  }
  const start = from ?? first;
  const stop = to ?? last;
  const quick = QUICK_PERIODS.find((entry) => entry.days !== null && stop === last && start === addDays(last, 1 - entry.days));
  return quick ? { kind: "quick", id: quick.id } : { kind: "custom", from: start, to: stop };
}

/** The days a period writes in the address: all time writes none. */
export function daysOfPeriod(period: Period, last: string): [string | null, string | null] {
  if (period.kind === "custom") {
    return [period.from, period.to];
  }
  const days = QUICK_PERIODS.find((entry) => entry.id === period.id)?.days ?? null;
  return days === null ? [null, null] : [addDays(last, 1 - days), last];
}

const NOTE = "The ranges count back from the last bar of this dataset. Rows and candles outside the range are left out of the Table and the Chart; SQL reads the whole dataset.";

export function ExploreBar(props: ExploreBarProps) {
  const { view, symbols, shown } = props;
  const options: Option[] = symbols.map((symbol) => ({ value: symbol, label: symbol }));
  const sql = view === "sql";
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={3} align="end" wrap>
        <Segmented
          label="How to look at the rows"
          value={view}
          options={[
            { value: "table", label: "Table" },
            { value: "chart", label: "Chart" },
            { value: "sql", label: "SQL" },
          ]}
          onChange={(value) => props.onView(value === "sql" || value === "chart" ? value : "table")}
        />
        <MultiSelect
          label="Symbols"
          unit={{ one: "symbol", other: "symbols" }}
          options={options}
          values={shown}
          onChange={props.onSymbols}
          placeholder="All symbols"
          disabled={sql}
        />
        {!sql && props.first && props.last ? (
          <PeriodPicker
            value={periodOfDays(props.from, props.to, props.first, props.last)}
            today={props.last}
            earliest={props.first}
            note={NOTE}
            onChange={(period) => {
              const [from, to] = daysOfPeriod(period, props.last ?? "");
              props.onPeriod(from, to);
            }}
          />
        ) : null}
        {props.bar ? <Badge label={`Bar ${props.bar}`} tone="muted" quiet verbatim /> : null}
        {props.count ? (
          <Text size="sm" tone="muted" variant="number" announce>
            {props.count}
          </Text>
        ) : null}
      </Stack>
      {sql ? (
        <Text size="sm" tone="muted">
          A query reads the whole dataset: name the symbols and the days in its WHERE.
        </Text>
      ) : null}
    </Stack>
  );
}
