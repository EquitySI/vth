import type { ResearchApi } from "../../api/research";
import { Card, EmptyState, Notice, PriceChart, Select, Skeleton, Stack, Table, Text, type Column } from "../../design/primitives";
import type { Preview } from "../../api/types";
import { ErrorText } from "../alphas/parts";
import { nowIso } from "../runs/useResearch";
import { useResource } from "../shared/resource";
import { formatCount, formatDate, plural } from "../shared/format";
import { candlesOf, formatCell, missingCandles, type Cell } from "./preview";

// The rows of a dataset as the Table or the Chart (Spec 16 section 18.13): one `data preview` answer, for one symbol,
// read both ways. The phone does not send `data query` or `data bars` (Spec 30 section 4.1), so this is the first
// rows the preview holds, not a window over the whole file.

export interface PreviewPaneProps {
  api: ResearchApi;
  id: string;
  symbols: readonly string[];
  symbol: string;
  view: "table" | "chart";
  onSymbol: (symbol: string) => void;
}

const number = (value: number) => new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(value);
const compact = (value: number) => new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value);

export function PreviewPane({ api, id, symbols, symbol, view, onSymbol }: PreviewPaneProps) {
  const resource = useResource((signal) => api.preview(id, symbol === "" ? null : symbol, signal), { now: nowIso, isEmpty: (preview) => preview.rows.length === 0 });
  const { state } = resource;
  return (
    <Card title={view === "table" ? "Rows" : "Chart"} actions={state.stale && !state.error ? <Text size="sm" tone="muted">Updating</Text> : undefined}>
      <Stack gap={3}>
        {symbols.length > 1 ? (
          <Select
            label="Symbol"
            searchable={symbols.length > 8}
            value={symbol}
            options={symbols.map((item) => ({ value: item, label: item }))}
            onChange={onSymbol}
          />
        ) : null}
        {state.status === "loading" ? (
          <Skeleton label={view === "table" ? "Loading the rows" : "Loading the chart"} shape={view === "table" ? "grouped" : "chart"} rows={6} slow={state.slow} />
        ) : !state.data ? (
          <Notice tone="danger" title="The rows did not load" action={{ label: "Try again", onPress: resource.retry }}>
            <ErrorText error={state.error} />
          </Notice>
        ) : state.data.rows.length === 0 ? (
          <EmptyState icon="database" title={symbol === "" ? "No rows" : `No rows for ${symbol}`} />
        ) : view === "table" ? (
          <RowsTable preview={state.data} />
        ) : (
          <Candles preview={state.data} symbol={symbol} />
        )}
      </Stack>
    </Card>
  );
}

function RowsTable({ preview }: { preview: Preview }) {
  type Line = { cells: Cell[]; n: number };
  const columns: Column<Line>[] = preview.columns.map((name, index) => ({
    key: name,
    header: name,
    primary: index === 0,
    keep: index === 0,
    align: index === 0 ? undefined : "end",
    cell: (row) => (
      <Text size="sm" variant={index === 0 ? "mono" : "number"} nowrap>
        {formatCell(row.cells[index])}
      </Text>
    ),
  }));
  return (
    <Stack gap={2}>
      <Table label="Rows of the dataset" dense columns={columns} rows={preview.rows.map((cells, n) => ({ cells, n }))} rowKey={(row) => String(row.n)} />
      <Text size="sm" tone="muted">{`The first ${plural(preview.rows.length, "row")} of ${formatCount(preview.total)}. The PC shows the rest.`}</Text>
    </Stack>
  );
}

function Candles({ preview, symbol }: { preview: Preview; symbol: string }) {
  const missing = missingCandles(preview.columns);
  if (missing.length > 0) {
    return (
      <Notice tone="info" title="No candles for this dataset">
        {`It has no ${missing.join(", ")} ${missing.length === 1 ? "column" : "columns"}. The Table view shows its rows.`}
      </Notice>
    );
  }
  const bars = candlesOf(preview);
  const first = bars[0];
  const last = bars[bars.length - 1];
  if (!first || !last) {
    return <Text tone="muted">These rows have no readable time, so there is nothing to draw. The Table view shows them.</Text>;
  }
  const name = symbol === "" ? "the dataset" : symbol;
  return (
    <Stack gap={2}>
      <PriceChart
        label={`${name} price and volume from ${formatDate(new Date(first.t).toISOString())} to ${formatDate(new Date(last.t).toISOString())}: opens at ${first.open === null ? "-" : number(first.open)}, closes at ${last.close === null ? "-" : number(last.close)}.`}
        name={`${name} bars`}
        bars={bars}
        priceFormat={number}
        volumeFormat={number}
        axisFormat={compact}
        xFormat={(t) => formatDate(new Date(t).toISOString())}
      />
      <Text size="sm" tone="muted" announce>{`The first ${plural(bars.length, "bar")} of ${formatCount(preview.total)}, as the table shows them.`}</Text>
    </Stack>
  );
}
