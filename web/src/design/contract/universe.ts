import type { IsoTime } from "./common";

// The dataset model of the owner's review of 2026-12-07 (card items 13 to 15). No specification has it yet, so
// every type here is assumed (GAP) and listed in the pull request.
// - A dataset is general, never per symbol: one per broker, market type and bar size ("binance_spot_1d").
// - A broker's market has one symbol list, shared by its bar sizes: the default top 100, changed by the user.
// - A download fetches only the symbols of that list.
// - An alpha picks its symbols by filtering, over several markets and asset types, at one bar size.

export type MarketType = "stock" | "futures" | "spot" | "perpetual";

export type BarSize = "1m" | "1d";

export const BAR_SIZES: readonly BarSize[] = ["1m", "1d"];

/** A broker's market: "binance_spot", "binance_perp", "dnse_stock", "dnse_futures". */
export type MarketId = string;

export interface SymbolEntry {
  symbol: string;
  name: string;
  /** The sector of a stock, the group of a coin ("Banks", "Layer 1"); null when the source says none. */
  category: string | null;
  /** Place by traded value in the default top 100; null for a symbol the user added from further down. */
  rank: number | null;
  /** The traded value of the 24 hours read when the market was ranked, in the market's currency; `null` where the source
   * serves none (Spec 16 section 13.4, D-131). A symbol with no value never passes a least value and sorts after every
   * value (Spec 27 section 15.7). */
  value_per_day: number | null;
  /** The source market the entry came from (`data markets list`): a broker market can span several, as DNSE's exchanges. */
  source_market?: string | null | undefined;
}

export interface MarketSymbols {
  id: MarketId;
  broker: string;
  broker_name: string;
  type: MarketType;
  currency: string;
  /** The configured list, by rank, added symbols after: what a download fetches. */
  symbols: SymbolEntry[];
  /** How many symbols the default holds (100, or all of a market that has fewer). */
  default_count: number;
  /** Symbols of the list that the default does not hold. */
  added: string[];
  /** Symbols of the default that the user took out. */
  removed: string[];
  /** When the user last changed the list; null while it is the default. */
  changed: IsoTime | null;
  /** Per bar size: the symbols the dataset holds now, none when it is not downloaded. It can hold a removed one. */
  downloaded: Record<BarSize, string[]>;
}

export interface UniverseFilter {
  /** Part of a symbol or a name. */
  search: string;
  /** [] is every category. */
  categories: string[];
  /** The first N of each market by traded value; null is all. */
  top: number | null;
  /** The least traded value a day; null is any. */
  min_value: number | null;
}

/** The data an alpha reads, chosen when it is created. */
export interface Universe {
  bar: BarSize;
  /** Each means the dataset "<market>_<bar>". */
  markets: MarketId[];
  filter: UniverseFilter;
  /** Instrument keys ("binance_spot:BTCUSDT") ticked by hand beyond the filter. */
  include: string[];
  /** Instrument keys unticked from what the filter found. */
  exclude: string[];
}

export const datasetId = (market: MarketId, bar: BarSize): string => `${market}_${bar}`;

export const instrumentKey = (market: MarketId, symbol: string): string => `${market}:${symbol}`;

export const NO_FILTER: UniverseFilter = { search: "", categories: [], top: null, min_value: null };

export interface UniverseApi {
  /** Every broker's market with its symbol list. */
  markets(signal?: AbortSignal): Promise<MarketSymbols[]>;
  /** Replace a market's list; the answer is the market as it now is. PC only. */
  setList(market: MarketId, symbols: string[], signal?: AbortSignal): Promise<MarketSymbols>;
  /** Go back to the default list. PC only. */
  resetList(market: MarketId, signal?: AbortSignal): Promise<MarketSymbols>;
  /** Symbols the broker lists, for adding one to a list. */
  find(market: MarketId, query: string, signal?: AbortSignal): Promise<SymbolEntry[]>;
}
