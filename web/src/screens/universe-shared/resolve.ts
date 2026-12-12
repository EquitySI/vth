import { NO_FILTER, datasetId, instrumentKey } from "../../design/contract/universe";
import type { MarketId, MarketSymbols, MarketType, SymbolEntry, Universe, UniverseFilter } from "../../design/contract/universe";

// What a universe means on the markets as they are now: which symbols the filter finds, which are ticked, which
// datasets they come from and which of them are not downloaded. Only the symbols of a market's list can be chosen,
// because a download fetches only those.

export const TYPE_WORD: Record<MarketType, string> = { stock: "Stocks", futures: "Futures", spot: "Spot", perpetual: "Perpetuals" };

/** "Binance Spot"; a local dataset (New alpha, offline) is named by its own words, "sample_panel (local dataset)". */
export const marketLabel = (market: Pick<MarketSymbols, "broker" | "broker_name" | "type">): string =>
  market.broker === "local" ? market.broker_name : `${market.broker_name} ${TYPE_WORD[market.type]}`;

export const EMPTY_UNIVERSE: Universe = { bar: "1d", markets: [], filter: NO_FILTER, include: [], exclude: [] };

export interface Instrument {
  key: string;
  market: MarketSymbols;
  entry: SymbolEntry;
  /** The filter finds it; else it is here because it was added by hand. */
  matched: boolean;
  chosen: boolean;
  /** The dataset at the universe's bar size holds it. */
  held: boolean;
}

export interface DatasetPart {
  id: string;
  market: MarketSymbols;
  count: number;
  /** Chosen symbols the dataset does not hold. */
  missing: string[];
}

export interface Resolved {
  /** What the table lists: added by hand first, then what the filter found, the markets taking turns. */
  rows: Instrument[];
  /** The ticked ones, as `universe.resolve` gives them (Spec 27 section 15.7): by market in the universe's order, what the
   * filter found as sorted, then the symbols added by hand, sorted the same way. */
  chosen: Instrument[];
  /** The datasets with at least one ticked symbol, in the order the markets were picked. */
  datasets: DatasetPart[];
  missing: number;
}

/** The order of a market's symbols (Spec 27 section 15.7): by traded value from high to low, a symbol with no value after
 * every value, then by rank (none last), then by symbol. */
export function compareEntries(a: SymbolEntry, b: SymbolEntry): number {
  if ((a.value_per_day === null) !== (b.value_per_day === null)) {
    return a.value_per_day === null ? 1 : -1;
  }
  if (a.value_per_day !== null && b.value_per_day !== null && a.value_per_day !== b.value_per_day) {
    return b.value_per_day - a.value_per_day;
  }
  if ((a.rank === null) !== (b.rank === null)) {
    return a.rank === null ? 1 : -1;
  }
  if (a.rank !== null && b.rank !== null && a.rank !== b.rank) {
    return a.rank - b.rank;
  }
  return a.symbol < b.symbol ? -1 : a.symbol > b.symbol ? 1 : 0;
}

function matching(market: MarketSymbols, filter: UniverseFilter): SymbolEntry[] {
  const text = filter.search.trim().toLowerCase();
  const found = market.symbols
    .filter(
      (entry) =>
        (text === "" || entry.symbol.toLowerCase().includes(text) || entry.name.toLowerCase().includes(text)) &&
        (filter.categories.length === 0 || (entry.category !== null && filter.categories.includes(entry.category))) &&
        // A symbol with no value never passes a least value.
        (filter.min_value === null || (entry.value_per_day !== null && entry.value_per_day >= filter.min_value)),
    )
    .sort(compareEntries);
  // "First N" counts what the other filters left, so "top 5 banks" is five banks.
  return filter.top === null ? found : found.slice(0, filter.top);
}

export function pickedMarkets(universe: Pick<Universe, "markets">, markets: readonly MarketSymbols[]): MarketSymbols[] {
  return universe.markets.flatMap((id) => markets.filter((market) => market.id === id));
}

export function resolveUniverse(universe: Universe, markets: readonly MarketSymbols[]): Resolved {
  const include = new Set(universe.include);
  const exclude = new Set(universe.exclude);
  const byHand: Instrument[] = [];
  const found: Instrument[][] = [];
  const ordered: Instrument[] = [];
  for (const market of pickedMarkets(universe, markets)) {
    const held = new Set(market.downloaded[universe.bar]);
    const matches = matching(market, universe.filter);
    const matched = new Set(matches.map((entry) => entry.symbol));
    const instrument = (entry: SymbolEntry): Instrument => {
      const key = instrumentKey(market.id, entry.symbol);
      const isMatch = matched.has(entry.symbol);
      return { key, market, entry, matched: isMatch, chosen: !exclude.has(key) && (isMatch || include.has(key)), held: held.has(entry.symbol) };
    };
    const own = market.symbols.filter((entry) => !matched.has(entry.symbol) && include.has(instrumentKey(market.id, entry.symbol))).sort(compareEntries).map(instrument);
    byHand.push(...own);
    found.push(matches.map(instrument));
    ordered.push(...matches.map(instrument), ...own);
  }
  const longest = Math.max(0, ...found.map((list) => list.length));
  const turns = Array.from({ length: longest }, (_, place) => found.flatMap((list) => list.slice(place, place + 1))).flat();
  const rows = [...byHand, ...turns];
  const chosen = ordered.filter((row) => row.chosen);
  const datasets = pickedMarkets(universe, markets).flatMap((market) => {
    const own = chosen.filter((row) => row.market.id === market.id);
    return own.length === 0
      ? []
      : [{ id: datasetId(market.id, universe.bar), market, count: own.length, missing: own.filter((row) => !row.held).map((row) => row.entry.symbol) }];
  });
  return { rows, chosen, datasets, missing: datasets.reduce((sum, part) => sum + part.missing.length, 0) };
}

/** Tick or untick one: an untick of a match is remembered, and so is a tick beyond the filter. */
export function toggleInstrument(universe: Universe, row: Pick<Instrument, "key" | "chosen" | "matched">): Universe {
  const without = (list: string[]) => list.filter((key) => key !== row.key);
  if (row.chosen) {
    return { ...universe, include: without(universe.include), exclude: row.matched ? [...without(universe.exclude), row.key] : without(universe.exclude) };
  }
  return { ...universe, exclude: without(universe.exclude), include: row.matched ? without(universe.include) : [...without(universe.include), row.key] };
}

export function toggleMarket(universe: Universe, id: MarketId): Universe {
  const markets = universe.markets.includes(id) ? universe.markets.filter((market) => market !== id) : [...universe.markets, id];
  return { ...universe, markets };
}

/** Symbols of the picked lists that are not ticked and that the words find, for adding one by hand. */
export function addable(universe: Universe, markets: readonly MarketSymbols[], query: string, limit = 20): Instrument[] {
  const text = query.trim().toLowerCase();
  const chosen = new Set(resolveUniverse(universe, markets).chosen.map((row) => row.key));
  const matched = new Set(resolveUniverse({ ...universe, include: [], exclude: [] }, markets).rows.map((row) => row.key));
  return resolveUniverse({ ...universe, filter: NO_FILTER, include: [], exclude: [] }, markets)
    .rows.filter((row) => !chosen.has(row.key) && (text === "" || row.entry.symbol.toLowerCase().includes(text) || row.entry.name.toLowerCase().includes(text)))
    .slice(0, limit)
    .map((row) => ({ ...row, chosen: false, matched: matched.has(row.key) }));
}

// ------------------------------------------------------------------------------------------ words

const COMPACT = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

export const formatValue = (value: number | null): string => (value === null ? "-" : COMPACT.format(value));

/** "binance_spot_1d +1": the datasets of an alpha where there is room for one name. */
export function datasetsShort(universe: Pick<Universe, "bar" | "markets">): string {
  const [first, ...rest] = universe.markets;
  if (first === undefined) {
    return "-";
  }
  return `${datasetId(first, universe.bar)}${rest.length > 0 ? ` +${rest.length}` : ""}`;
}

export const datasetsLine = (universe: Pick<Universe, "bar" | "markets">): string =>
  universe.markets.length === 0 ? "No dataset" : universe.markets.map((market) => datasetId(market, universe.bar)).join(", ");

const count = (n: number, word: string): string => `${n.toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;

/** "40 symbols from 2 datasets: Binance Spot, Binance Perpetuals". */
export function summaryLine(universe: Pick<Universe, "markets">, resolved: Resolved): string {
  if (resolved.chosen.length === 0) {
    return universe.markets.length === 0 ? "No symbols yet. Pick a market." : "No symbols. Loosen the filter or tick one.";
  }
  const names = resolved.datasets.map((part) => marketLabel(part.market)).join(", ");
  return `${count(resolved.chosen.length, "symbol")} from ${count(resolved.datasets.length, "dataset")}: ${names}`;
}

/** The filter of a universe in words: "Banks; first 20 of each market by traded value; 1 added by hand". */
export function filterWords(universe: Universe): string {
  const { filter } = universe;
  const mine = (key: string) => universe.markets.some((market) => key.startsWith(`${market}:`));
  const added = universe.include.filter(mine).length;
  const out = universe.exclude.filter(mine).length;
  const parts = [
    filter.search.trim() === "" ? null : `matching "${filter.search.trim()}"`,
    filter.categories.length === 0 ? null : filter.categories.join(" or "),
    filter.min_value === null ? null : `traded value at least ${formatValue(filter.min_value)} a day`,
    filter.top === null ? null : `first ${filter.top} of each market by traded value`,
  ].filter((part) => part !== null);
  const words = [parts.length === 0 ? "every symbol of the list" : parts.join("; "), added > 0 ? `${added} added by hand` : null, out > 0 ? `${out} left out` : null]
    .filter((part) => part !== null)
    .join("; ");
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}`;
}
