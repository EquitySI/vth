import { describe, expect, it } from "vitest";
import type { MarketSymbols, SymbolEntry, Universe } from "../src/design/contract/universe";
import { EMPTY_UNIVERSE, addable, datasetsLine, datasetsShort, filterWords, resolveUniverse, summaryLine, toggleInstrument } from "../src/screens/universe-shared/resolve";

// The resolve rule of Spec 27 section 15.7 (`universe.resolve`) on two lists written here: per market, the symbols whose
// symbol or name holds `search`, whose category is picked and whose value a day reaches `min_value`, by value from high to
// low, the first `top`; then `include` is added and `exclude` taken out. A symbol with no value never passes `min_value` and
// sorts after every value, then by rank, then by symbol.

const entry = (symbol: string, value_per_day: number | null, rank: number | null, extra: Partial<SymbolEntry> = {}): SymbolEntry => ({
  symbol,
  name: `${symbol} coin`,
  category: null,
  rank,
  value_per_day,
  ...extra,
});

const market = (id: string, symbols: SymbolEntry[], held: string[], extra: Partial<MarketSymbols> = {}): MarketSymbols => ({
  id,
  broker: id.split("_")[0] ?? id,
  broker_name: id === "bybit_spot" ? "Bybit" : "Binance",
  type: "spot",
  currency: "USDT",
  symbols,
  default_count: symbols.length,
  added: [],
  removed: [],
  changed: null,
  downloaded: { "1d": held, "1m": [] },
  ...extra,
});

const BINANCE = market(
  "binance_spot",
  [
    entry("BTCUSDT", 9_000_000, 1, { category: "Layer 1" }),
    entry("ETHUSDT", 5_000_000, 2, { category: "Layer 1" }),
    entry("USDCUSDT", 4_000_000, 3, { category: "Stable" }),
    entry("SOLUSDT", 1_000_000, 4, { category: "Layer 1" }),
    entry("ZZZUSDT", null, 6),
    entry("AAAUSDT", null, 5),
    entry("NORANKUSDT", null, null),
  ],
  ["BTCUSDT", "ETHUSDT", "USDCUSDT", "SOLUSDT"],
);
const BYBIT = market(
  "bybit_spot",
  [entry("BTCUSDT", 8_000_000, 1), entry("TONUSDT", 700_000, 2, { name: "Toncoin" }), entry("DOGEUSDT", 300_000, 3)],
  ["BTCUSDT"],
);
const LISTS = [BINANCE, BYBIT];

const universe = (patch: Partial<Universe> = {}): Universe => ({ ...EMPTY_UNIVERSE, ...patch });
const filter = (patch: Partial<Universe["filter"]>) => ({ ...EMPTY_UNIVERSE.filter, ...patch });
const keys = (u: Universe) => resolveUniverse(u, LISTS).chosen.map((row) => row.key);

describe("resolveUniverse over two written lists", () => {
  it("chooses nothing with no market", () => {
    const resolved = resolveUniverse(universe(), LISTS);
    expect(resolved.chosen).toEqual([]);
    expect(summaryLine(universe(), resolved)).toBe("No symbols yet. Pick a market.");
  });

  it("chooses the whole list of a market by value, no value last, then by rank, then by symbol", () => {
    expect(keys(universe({ markets: ["binance_spot"] }))).toEqual([
      "binance_spot:BTCUSDT",
      "binance_spot:ETHUSDT",
      "binance_spot:USDCUSDT",
      "binance_spot:SOLUSDT",
      "binance_spot:AAAUSDT",
      "binance_spot:ZZZUSDT",
      "binance_spot:NORANKUSDT",
    ]);
  });

  it("takes the first `top` of each market, the markets in the order of the universe", () => {
    expect(keys(universe({ markets: ["bybit_spot", "binance_spot"], filter: filter({ top: 2 }) }))).toEqual([
      "bybit_spot:BTCUSDT",
      "bybit_spot:TONUSDT",
      "binance_spot:BTCUSDT",
      "binance_spot:ETHUSDT",
    ]);
  });

  it("lets a symbol with no value into the top only after every value", () => {
    expect(keys(universe({ markets: ["binance_spot"], filter: filter({ top: 5 }) })).slice(3)).toEqual(["binance_spot:SOLUSDT", "binance_spot:AAAUSDT"]);
  });

  it("never lets a symbol with no value pass min_value", () => {
    const chosen = keys(universe({ markets: ["binance_spot"], filter: filter({ min_value: 1_000_000 }) }));
    expect(chosen).toEqual(["binance_spot:BTCUSDT", "binance_spot:ETHUSDT", "binance_spot:USDCUSDT", "binance_spot:SOLUSDT"]);
    expect(keys(universe({ markets: ["binance_spot"], filter: filter({ min_value: 0 }) }))).not.toContain("binance_spot:AAAUSDT");
  });

  it("counts `top` after the other filters", () => {
    expect(keys(universe({ markets: ["binance_spot"], filter: filter({ categories: ["Layer 1"], top: 2 }) }))).toEqual(["binance_spot:BTCUSDT", "binance_spot:ETHUSDT"]);
    expect(keys(universe({ markets: ["binance_spot"], filter: filter({ categories: ["Stable"], top: 2 }) }))).toEqual(["binance_spot:USDCUSDT"]);
  });

  it("matches the search in the symbol or the name, in any case", () => {
    expect(keys(universe({ markets: ["bybit_spot"], filter: filter({ search: " toncoin " }) }))).toEqual(["bybit_spot:TONUSDT"]);
    expect(keys(universe({ markets: ["bybit_spot"], filter: filter({ search: "doge" }) }))).toEqual(["bybit_spot:DOGEUSDT"]);
  });

  it("adds `include` after what the filter found and takes `exclude` out", () => {
    const picked = universe({
      markets: ["binance_spot", "bybit_spot"],
      filter: filter({ top: 1 }),
      include: ["bybit_spot:TONUSDT", "binance_spot:SOLUSDT"],
      exclude: ["bybit_spot:BTCUSDT"],
    });
    expect(keys(picked)).toEqual(["binance_spot:BTCUSDT", "binance_spot:SOLUSDT", "bybit_spot:TONUSDT"]);
  });

  it("chooses no symbol that is not on a list, whatever `include` says", () => {
    const picked = universe({ markets: ["binance_spot"], filter: filter({ top: 1 }), include: ["binance_spot:MATICUSDT", "kraken_spot:BTCUSD"] });
    expect(keys(picked)).toEqual(["binance_spot:BTCUSDT"]);
  });

  it("changes nothing for an `exclude` that is not chosen", () => {
    expect(keys(universe({ markets: ["bybit_spot"], filter: filter({ top: 1 }), exclude: ["bybit_spot:DOGEUSDT"] }))).toEqual(["bybit_spot:BTCUSDT"]);
  });

  it("names the dataset of each market at the bar size and the symbols it does not hold", () => {
    const picked = universe({ markets: ["binance_spot", "bybit_spot"], filter: filter({ top: 3 }) });
    const resolved = resolveUniverse(picked, LISTS);
    expect(resolved.datasets.map((part) => [part.id, part.count, part.missing])).toEqual([
      ["binance_spot_1d", 3, []],
      ["bybit_spot_1d", 3, ["TONUSDT", "DOGEUSDT"]],
    ]);
    expect(resolved.missing).toBe(2);
    expect(summaryLine(picked, resolved)).toBe("6 symbols from 2 datasets: Binance Spot, Bybit Spot");
    // At 1m no list is downloaded.
    expect(resolveUniverse({ ...picked, bar: "1m" }, LISTS).datasets.map((part) => part.id)).toEqual(["binance_spot_1m", "bybit_spot_1m"]);
  });

  it("ticks and unticks by hand, and takes both back", () => {
    let picked = universe({ markets: ["binance_spot"], filter: filter({ top: 2 }) });
    const first = resolveUniverse(picked, LISTS).rows[0];
    expect(first).toBeDefined();
    picked = toggleInstrument(picked, first!);
    expect(picked.exclude).toEqual(["binance_spot:BTCUSDT"]);
    for (const extra of addable(picked, LISTS, "SOLUSDT")) picked = toggleInstrument(picked, extra);
    expect(picked.include).toEqual(["binance_spot:SOLUSDT"]);
    expect(keys(picked)).toEqual(["binance_spot:ETHUSDT", "binance_spot:SOLUSDT"]);
    expect(filterWords(picked)).toBe("First 2 of each market by traded value; 1 added by hand; 1 left out");
    expect(addable(universe({ markets: ["binance_spot"] }), LISTS, "MATIC")).toEqual([]);
  });

  it("names the datasets shortly and in full", () => {
    expect(datasetsShort({ bar: "1d", markets: ["binance_spot", "bybit_spot"] })).toBe("binance_spot_1d +1");
    expect(datasetsShort({ bar: "1m", markets: [] })).toBe("-");
    expect(datasetsLine({ bar: "1d", markets: ["binance_spot", "bybit_spot"] })).toBe("binance_spot_1d, bybit_spot_1d");
    expect(datasetsLine({ bar: "1d", markets: [] })).toBe("No dataset");
  });
});
