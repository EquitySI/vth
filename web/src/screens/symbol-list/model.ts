import { BAR_SIZES, datasetId, type BarSize, type MarketSymbols, type SymbolEntry } from "../../design/contract/universe";

// The symbol list's own state and what it reads from a market: what each dataset misses, and what stays
// held after a symbol is taken out.

/** The most symbols a list holds, and a download fetches (Spec 27 section 15.6). */
export const LIST_LIMIT = 500;
/** The most answers a search of the broker's symbols lists (`data markets find`). */
export const FIND_LIMIT = 50;

export interface ListEdit {
  search: string;
  picked: string[];
  /** What the add box holds, and what the broker has for it (null while it is asked). */
  adding: { query: string; found: SymbolEntry[] | null };
  resetting: boolean;
  /** The change that is out, which keeps its button busy and takes no second press: Remove, Add, Add back, Reset or a Refresh. */
  busy: boolean;
  /** Why the last change was refused, verbatim. */
  error: string | null;
}

export const initialEdit = (): ListEdit => ({
  search: "",
  picked: [],
  adding: { query: "", found: null },
  resetting: false,
  busy: false,
  error: null,
});

export type DatasetState = "downloaded" | "not_downloaded" | "downloading" | "failed";

/** What a dataset of the market is, per bar size (`data list --all`). */
export interface ListDataset {
  id: string;
  state: DatasetState;
}

/** The market of the address with the state of its two datasets (Spec 16 section 18.44). */
export interface SymbolListData {
  market: MarketSymbols;
  datasets: Record<BarSize, ListDataset>;
}

export function visibleSymbols(market: MarketSymbols, search: string): SymbolEntry[] {
  const text = search.trim().toLowerCase();
  return text === ""
    ? market.symbols
    : market.symbols.filter((entry) => `${entry.symbol} ${entry.name} ${entry.category ?? ""}`.toLowerCase().includes(text));
}

export interface Gap {
  id: string;
  bar: BarSize;
  state: DatasetState;
  /** The symbols of the list the dataset does not hold; every one while it is not downloaded. */
  missing: string[];
}

/** Per bar size: its state and the symbols of the list it does not hold. */
export function gapsOf(data: SymbolListData): Gap[] {
  const { market } = data;
  return BAR_SIZES.map((bar) => {
    const held = new Set(market.downloaded[bar]);
    const dataset = data.datasets[bar];
    return {
      id: dataset.id,
      bar,
      state: dataset.state,
      missing: market.symbols.filter((entry) => !held.has(entry.symbol)).map((entry) => entry.symbol),
    };
  });
}

/** Without `data list --all` the state is told from what the market's files hold. */
export function datasetsOf(market: MarketSymbols, rows: readonly { id: string; state: string }[] | null): Record<BarSize, ListDataset> {
  const one = (bar: BarSize): ListDataset => {
    const id = datasetId(market.id, bar);
    const row = rows?.find((candidate) => candidate.id === id);
    const known: readonly string[] = ["downloaded", "not_downloaded", "downloading", "failed"];
    const state: DatasetState =
      row && known.includes(row.state) ? (row.state as DatasetState) : market.downloaded[bar].length > 0 ? "downloaded" : "not_downloaded";
    return { id, state };
  };
  return { "1m": one("1m"), "1d": one("1d") };
}

/** Symbols some dataset holds that the list no longer has. */
export function leftBehind(market: MarketSymbols): string[] {
  const listed = new Set(market.symbols.map((entry) => entry.symbol));
  return [...new Set(BAR_SIZES.flatMap((bar) => market.downloaded[bar]))].filter((symbol) => !listed.has(symbol));
}

/** "Default top 100", "Default, all 4" or "Changed on 8 Dec 2026": whether the list is the default. */
export function headerWords(market: Pick<MarketSymbols, "default_count" | "changed">, day: (iso: string) => string): string {
  if (market.changed !== null) {
    return `Changed on ${day(market.changed)}`;
  }
  return market.default_count < 100 ? `Default, all ${market.default_count}` : `Default top ${market.default_count}`;
}
