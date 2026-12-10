import type { MarketSymbols, Universe } from "../../../design/contract/universe";
import { EMPTY_UNIVERSE, addable, datasetsLine, datasetsShort, filterWords, namesShort, resolveUniverse, summaryLine, toggleInstrument } from "../resolve";

const entry = (symbol: string, rank: number, category: string, value: number) => ({ symbol, name: symbol, category, rank, value_per_day: value });

const market = (id: string, type: MarketSymbols["type"], symbols: MarketSymbols["symbols"], held: string[]): MarketSymbols => ({
  id,
  broker: "binance",
  broker_name: "Binance",
  type,
  currency: "USDT",
  symbols,
  default_count: symbols.length,
  added: [],
  removed: [],
  changed: null,
  downloaded: { "1m": [], "1d": held },
});

const markets = [
  market("binance_spot", "spot", [entry("BTCUSDT", 1, "Layer 1", 900), entry("ETHUSDT", 2, "Layer 1", 500), entry("UNIUSDT", 3, "DeFi", 50)], ["BTCUSDT", "ETHUSDT"]),
  market("binance_perp", "perpetual", [entry("BTCUSDT", 1, "Layer 1", 800), entry("SOLUSDT", 2, "Layer 1", 300)], ["BTCUSDT"]),
];
const universe = (patch: Partial<Universe> = {}): Universe => ({ ...EMPTY_UNIVERSE, ...patch });
const filter = (patch: Partial<Universe["filter"]>) => ({ ...EMPTY_UNIVERSE.filter, ...patch });

describe("resolveUniverse", () => {
  it("is empty with no market", () => {
    const resolved = resolveUniverse(universe(), markets);
    expect(resolved.chosen).toEqual([]);
    expect(summaryLine(universe(), resolved)).toBe("No symbols yet. Pick a market.");
  });

  it("takes the first N of each market, the markets taking turns", () => {
    const resolved = resolveUniverse(universe({ markets: ["binance_spot", "binance_perp"], filter: filter({ top: 2 }) }), markets);
    expect(resolved.rows.map((row) => row.key)).toEqual(["binance_spot:BTCUSDT", "binance_perp:BTCUSDT", "binance_spot:ETHUSDT", "binance_perp:SOLUSDT"]);
    expect(resolved.datasets.map((part) => part.id)).toEqual(["binance_spot_1d", "binance_perp_1d"]);
    expect(resolved.missing).toBe(1);
  });

  it("filters by category and traded value, and remembers an untick", () => {
    const picked = universe({ markets: ["binance_spot"], filter: filter({ categories: ["Layer 1"], min_value: 600 }) });
    const resolved = resolveUniverse(picked, markets);
    expect(resolved.chosen.map((row) => row.entry.symbol)).toEqual(["BTCUSDT"]);
    const off = toggleInstrument(picked, resolved.chosen[0]!);
    expect(off.exclude).toEqual(["binance_spot:BTCUSDT"]);
    expect(resolveUniverse(off, markets).chosen).toEqual([]);
  });

  it("offers the symbols that are not ticked", () => {
    const picked = universe({ markets: ["binance_spot"], filter: filter({ top: 1 }) });
    expect(addable(picked, markets, "eth").map((row) => row.key)).toEqual(["binance_spot:ETHUSDT"]);
  });
});

describe("the words", () => {
  it("names the datasets of a universe and of a list of names", () => {
    const picked = universe({ markets: ["binance_spot", "binance_perp"] });
    expect(datasetsShort(picked)).toBe("binance_spot_1d +1");
    expect(datasetsLine(picked)).toBe("binance_spot_1d, binance_perp_1d");
    expect(namesShort(["sample_panel", "majors_60m"])).toBe("sample_panel +1");
    expect(namesShort(["sample_panel"])).toBe("sample_panel");
    expect(namesShort([])).toBe("-");
  });

  it("says the filter in words", () => {
    const picked = universe({ markets: ["binance_spot"], filter: filter({ categories: ["DeFi"], top: 5 }), include: ["binance_spot:BTCUSDT"] });
    expect(filterWords(picked)).toBe("DeFi; first 5 of each market by traded value; 1 added by hand");
  });
});
