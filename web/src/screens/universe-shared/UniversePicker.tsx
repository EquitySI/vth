import { useState } from "react";
import { BAR_SIZES } from "../../design/contract/universe";
import type { MarketSymbols, Universe, UniverseFilter } from "../../design/contract/universe";
import {
  Badge,
  Button,
  Checkbox,
  DenseTable,
  FilterChips,
  Grid,
  Notice,
  SearchField,
  Segmented,
  Select,
  Stack,
  Text,
  type DenseColumn,
} from "../../design/primitives";
import {
  addable,
  formatValue,
  marketLabel,
  pickedMarkets,
  resolveUniverse,
  summaryLine,
  toggleInstrument,
  toggleMarket,
  type Instrument,
  type Resolved,
} from "./resolve";

// The one picker of an alpha's data: a bar size, markets across brokers and asset types, filters over their symbol
// lists, and the symbols found, each with a tick.

export interface UniversePickerProps {
  markets: readonly MarketSymbols[];
  value: Universe;
  onChange: (value: Universe) => void;
  /** Go to an address of this app: the download of a dataset that misses symbols. */
  onAddress: (address: string) => void;
}

/** Rows drawn at first, and added by each "Show more": a list of 100 does not push the rest off the page. */
const FIRST_ROWS = 10;
const MORE_ROWS = 50;

const TOPS = [10, 20, 30, 50];
const VALUES = [1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12];

function heldWords(market: MarketSymbols, bar: Universe["bar"]): string {
  const held = new Set(market.downloaded[bar]);
  const have = market.symbols.filter((entry) => held.has(entry.symbol)).length;
  const total = market.symbols.length;
  if (have === 0) {
    return `${total} symbols, not downloaded`;
  }
  return have === total ? `${total} symbols, downloaded` : `${have} of ${total} downloaded`;
}

export function UniversePicker({ markets, value, onChange, onAddress }: UniversePickerProps) {
  const [shown, setShown] = useState(FIRST_ROWS);
  const [query, setQuery] = useState("");
  const resolved = resolveUniverse(value, markets);
  const picked = pickedMarkets(value, markets);
  const filter = (patch: Partial<UniverseFilter>) => onChange({ ...value, filter: { ...value.filter, ...patch } });
  const categories = [...new Set(picked.flatMap((market) => market.symbols.flatMap((entry) => (entry.category ? [entry.category] : []))))].sort();
  const currencies = [...new Set(picked.map((market) => market.currency))];
  const found = picked.length === 0 ? [] : addable(value, markets, query);
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Text size="sm" tone="muted">Bar size</Text>
        <Segmented
          label="Bar size"
          size="sm"
          value={value.bar}
          options={BAR_SIZES.map((bar) => ({ value: bar, label: bar }))}
          onChange={(bar) => onChange({ ...value, bar: bar === "1m" ? "1m" : "1d" })}
        />
      </Stack>
      <Grid min={180} gap={2}>
        {markets.map((market) => (
          <Checkbox
            key={market.id}
            label={marketLabel(market)}
            hint={heldWords(market, value.bar)}
            checked={value.markets.includes(market.id)}
            onChange={() => onChange(toggleMarket(value, market.id))}
          />
        ))}
      </Grid>
      {picked.length === 0 ? null : (
        <Stack gap={2}>
          <Stack direction="row" gap={2} align="center" wrap>
            <SearchField label="Search symbol or name" value={value.filter.search} onChange={(search) => filter({ search })} />
            <Select
              label="Category"
              inline
              value=""
              placeholder={value.filter.categories.length === 0 ? "All" : `${value.filter.categories.length} picked`}
              options={categories.filter((category) => !value.filter.categories.includes(category)).map((category) => ({ value: category, label: category }))}
              onChange={(category) => filter({ categories: [...value.filter.categories, category] })}
            />
            <Select
              label="First by value"
              inline
              value={String(value.filter.top ?? "")}
              options={[{ value: "", label: "All" }, ...TOPS.map((top) => ({ value: String(top), label: `${top} per market` }))]}
              onChange={(top) => filter({ top: top === "" ? null : Number(top) })}
            />
            <Select
              label="Value a day"
              inline
              value={String(value.filter.min_value ?? "")}
              options={[{ value: "", label: "Any" }, ...VALUES.map((least) => ({ value: String(least), label: `At least ${formatValue(least)}` }))]}
              onChange={(least) => filter({ min_value: least === "" ? null : Number(least) })}
            />
          </Stack>
          {value.filter.categories.length > 0 ? (
            <FilterChips
              label="Categories"
              chips={value.filter.categories.map((category) => ({ id: category, label: category }))}
              onRemove={(id) => filter({ categories: value.filter.categories.filter((category) => category !== id) })}
              onClear={() => filter({ categories: [] })}
            />
          ) : null}
          {value.filter.min_value !== null && currencies.length > 1 ? (
            <Text size="sm" tone="warning">{`Value is in each market's own money (${currencies.join(", ")}).`}</Text>
          ) : null}
        </Stack>
      )}
      <Text weight="medium" announce>{summaryLine(value, resolved)}</Text>
      <Missing resolved={resolved} onAddress={onAddress} />
      {picked.length === 0 ? null : (
        <Stack gap={2}>
          {resolved.rows.length === 0 ? (
            <Text size="sm" tone="muted">No symbol of these lists matches the filter.</Text>
          ) : (
            <Symbols rows={resolved.rows.slice(0, shown)} chosen={resolved.chosen} onToggle={(row) => onChange(toggleInstrument(value, row))} />
          )}
          {resolved.rows.length > shown ? (
            <Stack direction="row" gap={2} align="center" wrap>
              <Text size="sm" tone="muted">{`Showing ${shown} of ${resolved.rows.length}`}</Text>
              <Button label={`Show ${Math.min(MORE_ROWS, resolved.rows.length - shown)} more`} variant="link" size="sm" onPress={() => setShown(shown + MORE_ROWS)} />
            </Stack>
          ) : null}
          <Stack direction="row" gap={2} align="center" wrap>
            <Select
              label="Add a symbol"
              value=""
              placeholder="Add a symbol by hand"
              bare
              options={found.map((row) => ({ value: row.key, label: row.entry.symbol, detail: `${marketLabel(row.market)}, ${row.entry.name}` }))}
              search={{ query, onQuery: setQuery, empty: "No symbol of these lists matches." }}
              onChange={(key) => {
                const row = found.find((candidate) => candidate.key === key);
                if (row) {
                  onChange(toggleInstrument(value, row));
                }
              }}
            />
            <Text size="sm" tone="muted">Only symbols of the lists. Add others to a list in Datasets.</Text>
          </Stack>
        </Stack>
      )}
    </Stack>
  );
}

/** The ticked symbols the datasets do not hold, and where to get them: Download opens the datasets list searched for the
 * dataset's id (`/research/datasets?q=<id>`), since `/research/datasets/download` takes no dataset (Spec 16 section 13.2). */
export function Missing({ resolved, onAddress }: { resolved: Resolved; onAddress?: ((address: string) => void) | undefined }) {
  if (resolved.missing === 0) {
    return null;
  }
  const short = resolved.datasets.filter((part) => part.missing.length > 0);
  return (
    <Notice tone="warning" title={resolved.missing === 1 ? "1 symbol is not downloaded" : `${resolved.missing} symbols are not downloaded`}>
      <Stack gap={1}>
        {short.map((part) => (
          <Stack key={part.id} direction="row" gap={2} align="center" wrap>
            <Text size="sm">{`${part.id}: ${part.missing.slice(0, 4).join(", ")}${part.missing.length > 4 ? ` and ${part.missing.length - 4} more` : ""}`}</Text>
            {onAddress ? (
              <Button label={`Download ${part.id}`} variant="link" size="sm" onPress={() => onAddress(`/research/datasets?q=${encodeURIComponent(part.id)}`)} />
            ) : null}
          </Stack>
        ))}
      </Stack>
    </Notice>
  );
}

function Symbols({ rows, chosen, onToggle }: { rows: Instrument[]; chosen: Instrument[]; onToggle: (row: Instrument) => void }) {
  const columns: DenseColumn<Instrument>[] = [
    { key: "symbol", header: "Symbol", primary: true, cell: (row) => <Text variant="mono" weight="medium" nowrap>{row.entry.symbol}</Text> },
    { key: "market", header: "Market", cell: (row) => <Text size="sm" nowrap>{marketLabel(row.market)}</Text> },
    { key: "category", header: "Category", drop: 2, cell: (row) => <Text size="sm" tone="muted" nowrap>{row.entry.category ?? "-"}</Text> },
    {
      key: "value",
      header: "Value a day",
      align: "end",
      drop: 2,
      cell: (row) => <Text variant="number" size="sm" nowrap>{row.entry.value_per_day === null ? "-" : `${formatValue(row.entry.value_per_day)} ${row.market.currency}`}</Text>,
    },
    { key: "data", header: "Data", cell: (row) => (row.held ? <Text size="sm" tone="muted">Held</Text> : <Badge label="Missing" tone="warning" />) },
  ];
  const byKey = new Map(rows.map((row) => [row.key, row]));
  return (
    <DenseTable
      label="Symbols found"
      columns={columns}
      rows={rows}
      rowKey={(row) => row.key}
      picks={{
        picked: chosen.map((row) => row.key),
        limit: Number.MAX_SAFE_INTEGER,
        label: (row) => `Use ${row.entry.symbol} of ${marketLabel(row.market)}`,
        onToggle: (key) => {
          const row = byKey.get(key);
          if (row) {
            onToggle(row);
          }
        },
      }}
    />
  );
}
