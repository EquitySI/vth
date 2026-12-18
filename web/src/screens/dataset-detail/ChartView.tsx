import type { ColumnInfo, DataBar, DataBars } from "../../design/contract/datasets";
import { Button, CandleChart, EmptyState, Notice, Skeleton, Stack, Tabs, Text, type PriceBar } from "../../design/primitives";
import { formatCount, formatDate, plural } from "../shared/format";
import type { BarsState } from "./ChartPane";

// The Chart view on the PC (UX-07 C1): candles with their volume under them for ONE symbol (the real app answers bars of one
// symbol per call), zoom, pan, a crosshair with a card, a last-price line, line or candles, linear or log. With several symbols
// picked, a strip of tabs above the chart switches between them. The symbols and the period are the toolbar's.

export interface ChartViewProps {
  columns: readonly ColumnInfo[];
  /** Every symbol of the dataset: a symbol of the address it does not hold has no rows. */
  symbols: readonly string[];
  /** The symbols picked in the toolbar; [] is every symbol of the dataset. */
  picked: readonly string[];
  /** The symbol drawn. */
  symbol: string;
  from: string | null;
  to: string | null;
  bars: BarsState;
  onSymbol: (symbol: string) => void;
  onClearPeriod: () => void;
  onRetry: () => void;
  /** The gallery draws a zoomed chart or one read before anyone points. */
  zoomed?: boolean | undefined;
  point?: number | undefined;
}

const number = (value: number) => new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(value);
/** A price on the axis: as many decimals as its size needs, no unit. */
const axisPrice = (value: number) => new Intl.NumberFormat("en-US", { maximumFractionDigits: Math.abs(value) >= 1000 ? 0 : Math.abs(value) >= 10 ? 1 : Math.abs(value) >= 1 ? 2 : 4 }).format(value);
const compact = (value: number) => new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value);
const withUnit = (unit: string | null) => (value: number) => (unit ? `${number(value)}\u00a0${unit}` : number(value));

export function priceBar(point: DataBar): PriceBar {
  const { open, high, low, close, volume, bars } = point;
  return { t: Date.parse(point.t), last: Date.parse(point.t_last), bars, open, high, low, close, volume };
}

function summary(data: DataBars): string {
  const first = data.points[0];
  const last = data.points[data.points.length - 1];
  if (!first || !last) {
    return `No bars of ${data.symbol}`;
  }
  const highs = data.points.flatMap((point) => (point.high === null ? [] : [point.high]));
  const lows = data.points.flatMap((point) => (point.low === null ? [] : [point.low]));
  const price = withUnit(data.unit);
  return `${data.symbol} price and volume from ${formatDate(first.t)} to ${formatDate(last.t_last)}: opens at ${first.open === null ? "-" : price(first.open)}, closes at ${last.close === null ? "-" : price(last.close)}, between ${price(Math.min(...lows))} and ${price(Math.max(...highs))}.`;
}

export function ChartView(props: ChartViewProps) {
  const { columns, picked, symbol, bars } = props;
  const missing = ["open", "high", "low", "close"].filter((name) => !columns.some((column) => column.name === name));
  if (missing.length > 0) {
    return (
      <Notice tone="info" title="No candles for this dataset">
        {`It has no ${missing.join(", ")} ${missing.length === 1 ? "column" : "columns"}. The Table view shows its rows.`}
      </Notice>
    );
  }
  const data = bars.data;
  const body = bars.error ? (
    <Notice tone="danger" title="The bars did not load" action={{ label: "Try again", onPress: props.onRetry }}>
      {bars.error.message}
    </Notice>
  ) : !data ? (
    <Skeleton label="Loading the bars" shape="chart" slow={bars.slow} />
  ) : data.points.length === 0 ? (
    <EmptyState icon="chart" title={props.symbols.includes(data.symbol) ? `No bars of ${data.symbol} in this period` : `No rows for ${data.symbol}`}>
      {props.from || props.to ? <Button variant="secondary" label="Show all bars" onPress={props.onClearPeriod} /> : null}
    </EmptyState>
  ) : (
    <Stack gap={2}>
      <CandleChart
        label={summary(data)}
        name={`${data.symbol} bars`}
        bars={data.points.map(priceBar)}
        priceFormat={withUnit(data.unit)}
        volumeFormat={withUnit(data.volume_unit)}
        axisFormat={axisPrice}
        volumeAxisFormat={compact}
        xFormat={(t) => formatDate(new Date(t).toISOString())}
        {...(props.zoomed ? { defaultWindow: { start: Math.floor(data.points.length * 0.55), count: Math.max(5, Math.floor(data.points.length * 0.2)) } } : {})}
        {...(props.point !== undefined ? { defaultPoint: props.point } : {})}
      />
      <Text size="sm" tone="muted" announce>
        {data.rows > data.points.length
          ? `${formatCount(data.rows)} bars of ${data.interval ?? "no fixed size"} drawn as ${plural(data.points.length, "candle")}: each is the first open, highest high, lowest low, last close and summed volume of its bars.`
          : `${plural(data.rows, "bar")} of ${data.interval ?? "no fixed size"} drawn as ${plural(data.points.length, "candle")}.`}
      </Text>
    </Stack>
  );
  return (
    <Stack gap={2}>
      {picked.length > 1 ? (
        <>
          <Text size="sm" tone="muted">
            A chart draws one symbol: the data comes one symbol per call. Pick another symbol below to draw it.
          </Text>
          <Tabs label="Symbols of the chart" tabs={picked.map((item) => ({ id: item, label: item }))} active={symbol} onSelect={props.onSymbol}>
            {body}
          </Tabs>
        </>
      ) : (
        body
      )}
    </Stack>
  );
}
