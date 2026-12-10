import type { ErrorView } from "../../design/contract/common";
import type { DataStats, DatasetDetail, RecipeLeg } from "../../design/contract/datasets";
import { Button, FactList, FactSection, Notice, ScrollTable, Select, Skeleton, Stack, Text, useDevice } from "../../design/primitives";
import { SYMBOL_LIST_PAGE } from "../datasets/entries";
import { formatBytes, formatMegabytes, heldText, missingOf, SAMPLE_LABEL, TYPE_LABEL, venueFull, venueLabel } from "../datasets/format";
import { EMPTY, formatCount, formatDateTime, formatMoney, formatPercent, plural } from "../shared/format";
import { formatFigure, formatGap, formatReturn } from "./format";

// What is known about a dataset (Spec 16 section 18.13): the file, the broker and the symbols it holds against
// its list, its columns and the figures of `vth data stats`. Beside the rows on the PC, under them in the
// app; every part opens and closes.

export interface StatsState {
  /** Null until it is loaded: it can take 30 s on a big file. */
  data: DataStats | null;
  slow: boolean;
  failure: ErrorView | null;
}

export interface FactsPanelProps {
  dataset: DatasetDetail;
  stats: StatsState;
  changed: readonly ("rows" | "end")[];
  statsSymbol: string | null;
  onSymbolList: (market: string) => void;
  /** Open the download form with this dataset picked. */
  onDownload: () => void;
  onStatsSymbol: (symbol: string) => void;
  onRetryStats: () => void;
}

/** How the memory figure is reached, in words (Spec 27 section 12.4), and whether it is held now. */
export function memoryNote(cached: boolean): string {
  const rule = "When a backtest loads it: rows x (8 x (1 + numeric columns) + 64) bytes.";
  return cached ? `${rule} The data cache holds it now.` : rule;
}

export function typeWords(dtype: string): string {
  return dtype.startsWith("Datetime") ? "Datetime (ns, UTC)" : dtype;
}

/** How many names a line gives before it counts the rest. */
const NAMED = 8;

function named(symbols: readonly string[]): string {
  return symbols.length > NAMED ? `${symbols.slice(0, NAMED).join(", ")} and ${formatCount(symbols.length - NAMED)} more` : symbols.join(", ");
}

function Symbols({ dataset, onSymbolList, onDownload }: Pick<FactsPanelProps, "dataset" | "onSymbolList" | "onDownload">) {
  const { platform } = useDevice();
  const market = dataset.market_id;
  if (!market) {
    return (
      <Text size="sm" tone="muted">
        {dataset.kind === "sample"
          ? `Generated on this PC, not downloaded: ${named(dataset.symbols)}. These are not prices of any market.`
          : `Holds ${plural(dataset.symbols.length, "symbol")}: ${named(dataset.symbols)}.`}
      </Text>
    );
  }
  const missing = missingOf(dataset);
  const listed = new Set(dataset.listed);
  const unlisted = dataset.symbols.filter((symbol) => !listed.has(symbol));
  return (
    <Stack gap={2} align="start">
      <Text size="sm" weight="medium">{`Holds ${heldText(dataset)} symbols of the list`}</Text>
      {missing.length > 0 ? <Text size="sm">{`Missing: ${named(missing)}`}</Text> : null}
      {unlisted.length > 0 ? (
        <Text size="sm" tone="muted">{`No longer on the list: ${named(unlisted)}. The bars stay and are not updated.`}</Text>
      ) : null}
      {SYMBOL_LIST_PAGE ? <Button variant="link" label="Open the symbol list" onPress={() => onSymbolList(market)} /> : null}
      {platform === "pc" && missing.length > 0 ? (
        <Button size="sm" variant="secondary" icon="download" label="Download missing" context={dataset.id} onPress={onDownload} />
      ) : null}
    </Stack>
  );
}

function Statistics(props: FactsPanelProps) {
  const { data, slow, failure } = props.stats;
  if (failure && !data) {
    return (
      <Notice tone="danger" title="The statistics did not load" action={{ label: "Try again", onPress: props.onRetryStats }}>
        {failure.message}
      </Notice>
    );
  }
  if (!data) {
    return (
      <Stack gap={2}>
        <Text size="sm" tone="muted">
          Computed from every row, which takes up to 30 seconds on a large dataset.
        </Text>
        <Skeleton label="Computing statistics" shape="rows" rows={4} slow={slow} slowText="Still computing. Millions of rows can take 30 seconds." />
      </Stack>
    );
  }
  const item = data.per_symbol.find((entry) => entry.symbol === props.statsSymbol) ?? data.per_symbol[0];
  return (
    <Stack gap={3}>
      {item ? (
        <>
          {data.per_symbol.length > 1 ? (
            <Select
              label="Symbol"
              searchable={data.per_symbol.length > 8}
              value={item.symbol}
              options={data.per_symbol.map((entry) => ({ value: entry.symbol, label: entry.symbol }))}
              onChange={props.onStatsSymbol}
            />
          ) : null}
          <FactList
            items={[
              { label: "Rows", value: formatCount(item.rows) },
              { label: "First close", value: formatFigure(item.first_close) },
              { label: "Last close", value: formatFigure(item.last_close) },
              { label: "Low to high", value: `${formatFigure(item.min_close)} to ${formatFigure(item.max_close)}` },
              { label: "Total return", value: formatReturn(item.total_return) },
              { label: "Max drawdown", value: formatPercent(item.max_drawdown) },
              { label: "Volatility per bar", value: formatPercent(item.volatility_per_bar) },
              { label: "Mean volume", value: formatFigure(item.mean_volume) },
              { label: "Avg value traded", value: formatMoney(item.avg_value_traded) },
              { label: "Zero-volume bars", value: formatCount(item.zero_volume_bars) },
              { label: "Gaps", value: formatCount(item.gaps) },
              { label: "Largest gap", value: item.largest_gap_seconds === null ? EMPTY : formatGap(item.largest_gap_seconds) },
            ]}
          />
        </>
      ) : null}
      <ScrollTable
        label="Statistics per column"
        stickyFirst
        head={["Column", "Nulls", "Min", "Max", "Mean", "Std", "25%", "Median", "75%", "Unique"]}
        align={["start", "end", "end", "end", "end", "end", "end", "end", "end", "end"]}
        rows={data.columns.map((column) => [
          column.name,
          formatCount(column.nulls),
          column.dtype.startsWith("Date") ? formatDateTime(typeof column.min === "string" ? column.min : null) : formatFigure(column.min),
          column.dtype.startsWith("Date") ? formatDateTime(typeof column.max === "string" ? column.max : null) : formatFigure(column.max),
          formatFigure(column.mean),
          formatFigure(column.std),
          formatFigure(column.p25),
          formatFigure(column.median),
          formatFigure(column.p75),
          column.unique === undefined ? EMPTY : formatCount(column.unique),
        ])}
      />
    </Stack>
  );
}

/** The legs a recipe records: the origin's, else the old recipe's, else the one leg of a renamed single-source download. */
export function legsOf(recipe: DatasetDetail["recipe"]): RecipeLeg[] {
  if (!recipe) {
    return [];
  }
  const legs = recipe.origin?.legs ?? recipe.legs;
  if (Array.isArray(legs)) {
    return legs;
  }
  const map = recipe.symbol_map;
  if (map && Object.keys(map).length > 0 && typeof recipe.source === "string" && typeof recipe.market === "string") {
    return [{ source: recipe.source, market: recipe.market, symbols: Array.isArray(recipe.symbols) ? (recipe.symbols as string[]) : Object.keys(map), symbol_map: map }];
  }
  return [];
}

const ORIGIN_WORDS: Record<string, string> = {
  download: "Downloaded from a source",
  import: "Imported from a file",
  merge: "Merged from other datasets",
  sample: "Generated on this PC",
  panel: "Built from the bar store",
};

/** What the dataset says of itself before its figures: the venue, the instruments of the venue and how it was made. */
function Venue({ dataset }: { dataset: DatasetDetail }) {
  const instruments = dataset.instruments;
  const full = venueFull(dataset);
  return (
    <Stack gap={2}>
      <Text size="sm" weight="medium">
        {venueLabel(dataset)}
      </Text>
      {full ? (
        <Text size="sm" tone="muted">
          {`A panel of ${plural(dataset.venues.length, "venue")}: ${full}.`}
        </Text>
      ) : null}
      {instruments.length === 0 ? (
        <Text size="sm" tone="muted">
          No instrument is recorded for this dataset.
        </Text>
      ) : (
        <ScrollTable
          label="Instruments"
          stickyFirst
          head={["Name", "Venue", "Vendor symbol", "Unit", "Scale"]}
          align={["start", "start", "start", "start", "end"]}
          rows={instruments.map((item) => [
            item.name,
            item.source && item.market ? `${item.source} ${item.market}` : EMPTY,
            item.vendor_symbol ?? EMPTY,
            item.unit ?? EMPTY,
            item.scale === null || item.scale === undefined ? EMPTY : String(item.scale),
          ])}
        />
      )}
    </Stack>
  );
}

function Origin({ dataset }: { dataset: DatasetDetail }) {
  const { recipe } = dataset;
  const origin = recipe?.origin ?? null;
  const legs = legsOf(recipe);
  const request = origin?.request ?? null;
  if (!recipe) {
    return (
      <Text size="sm" tone="muted">
        This file has no recipe: it was copied into the data folder or made before recipes were kept.
      </Text>
    );
  }
  const items = [
    ...(origin ? [{ label: "Made by", value: ORIGIN_WORDS[origin.type] ?? origin.type }] : []),
    ...(request?.start || request?.end ? [{ label: "Period asked", value: `${request.start?.slice(0, 10) ?? EMPTY} to ${request.end?.slice(0, 10) ?? EMPTY}` }] : []),
    ...(request?.symbols ? [{ label: "Symbols asked", value: formatCount(request.symbols.length) }] : []),
    ...(origin && origin.live !== undefined ? [{ label: "Kept up to date", value: origin.live ? "Yes, by the live feed" : "No" }] : []),
    ...(typeof recipe.updated === "string" ? [{ label: "Last updated", value: formatDateTime(recipe.updated) }] : []),
  ];
  return (
    <Stack gap={2}>
      {items.length > 0 ? <FactList items={items} /> : null}
      {legs.length > 0 ? (
        <ScrollTable
          label="Sources and symbol names"
          head={["Source", "Vendor symbol", "Name in the dataset", "Scale"]}
          align={["start", "start", "start", "end"]}
          rows={legs.flatMap((leg) =>
            leg.symbols.map((symbol) => [`${leg.source} / ${leg.market}`, symbol, leg.symbol_map?.[symbol] ?? symbol, leg.scale === null || leg.scale === undefined ? EMPTY : String(leg.scale)]),
          )}
        />
      ) : null}
    </Stack>
  );
}

export function FactsPanel(props: FactsPanelProps) {
  const { dataset, changed } = props;
  const { platform, widthClass } = useDevice();
  // A phone opens one part at a time: the rows are what the screen is for.
  const open = !(platform === "app" && widthClass === "phone");
  const marked = (text: string, what: "rows" | "end") => (changed.includes(what) ? `${text} (updated)` : text);
  return (
    <>
      <FactSection title="Dataset">
        <FactList
          items={[
            { label: "Broker", value: dataset.broker_name ?? (dataset.kind === "sample" ? SAMPLE_LABEL : EMPTY) },
            { label: "Market type", value: dataset.type ? TYPE_LABEL[dataset.type] : EMPTY },
            { label: "Bar size", value: dataset.interval },
            { label: "Rows", value: marked(formatCount(dataset.rows), "rows") },
            { label: "Symbols", value: plural(dataset.symbols.length, "symbol") },
            { label: "First bar", value: formatDateTime(dataset.start) },
            { label: "Last bar", value: marked(formatDateTime(dataset.end), "end") },
            { label: "On disk", value: formatBytes(dataset.size_bytes) },
            { label: "In memory", value: formatMegabytes(dataset.memory_bytes), note: memoryNote(dataset.cached) },
            { label: "Modified", value: formatDateTime(dataset.modified) },
            { label: "File", value: dataset.file, mono: true },
            { label: "Fingerprint", value: dataset.fingerprint, mono: true },
          ]}
        />
      </FactSection>
      <FactSection title="Venue">
        <Venue dataset={dataset} />
      </FactSection>
      <FactSection title="How it was made" defaultOpen={open}>
        <Origin dataset={dataset} />
      </FactSection>
      <FactSection title="Symbols">
        <Symbols dataset={dataset} onSymbolList={props.onSymbolList} onDownload={props.onDownload} />
      </FactSection>
      <FactSection title="Columns" defaultOpen={open}>
        <FactList items={dataset.columns.map((column) => ({ label: column.name, value: typeWords(column.dtype), mono: true }))} />
      </FactSection>
      <FactSection title="Statistics" defaultOpen={open}>
        <Statistics {...props} />
      </FactSection>
    </>
  );
}
