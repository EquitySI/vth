import { describe, expect, it } from "vitest";
import type { DatasetRow } from "../src/design/contract/datasets";
import { NO_FILTER, type Universe } from "../src/design/contract/universe";
import { exclusive, localMarkets, localRecipe, mergeMarkets } from "../src/screens/alpha-studio/localData";

// What New alpha offers from the datasets of the PC (QA-05 N-02): the markets the rows of `data list --all` make, the markets
// list laid over them, one kind of data at a time, and the recipe of an alpha over a local dataset.

const row = (over: Partial<DatasetRow>): DatasetRow =>
  ({ valid: true, problems: [], symbols: [], listed: [], kind: "market", market_id: null, broker: null, broker_name: null, type: null, interval: "1d", ...over }) as DatasetRow;

const SAMPLE = row({ id: "sample_panel", kind: "sample", interval: "60m", symbols: ["BTCUSDT", "ETHUSDT"] });
const SPOT_1D = row({ id: "binance_spot_1d", market_id: "binance_spot", broker: "binance", broker_name: "Binance", type: "spot", listed: ["BTCUSDT", "ETHUSDT"], symbols: ["BTCUSDT"] });
const SPOT_1M = row({ id: "binance_spot_1m", market_id: "binance_spot", broker: "binance", broker_name: "Binance", type: "spot", interval: "1m", listed: ["BTCUSDT", "ETHUSDT"] });
const NO_LIST = row({ id: "okx_spot_1d", market_id: "okx_spot", broker: "okx", broker_name: "OKX", type: "spot" });

const universe = (markets: string[], over: Partial<Universe> = {}): Universe => ({ bar: "1d", markets, filter: NO_FILTER, include: [], exclude: [], ...over });

describe("localMarkets", () => {
  it("makes one market of a broker's two bar sizes, with what each bar size holds, and one of each dataset that is no market's", () => {
    const [spot, panel, ...rest] = localMarkets([SAMPLE, SPOT_1M, SPOT_1D, NO_LIST]);
    expect(rest).toEqual([]);
    expect(spot).toMatchObject({ id: "binance_spot", broker_name: "Binance", type: "spot", downloaded: { "1d": ["BTCUSDT"], "1m": [] } });
    expect(spot?.symbols.map((entry) => entry.symbol)).toEqual(["BTCUSDT", "ETHUSDT"]);
    expect(panel).toMatchObject({ id: "local:sample_panel", broker: "local", downloaded: { "1d": ["BTCUSDT", "ETHUSDT"], "1m": ["BTCUSDT", "ETHUSDT"] } });
  });

  it("leaves out a market with no symbol and a dataset that is invalid, empty or at a bar size a recipe does not take", () => {
    const odd = [NO_LIST, row({ id: "bad", kind: "import", valid: false, symbols: ["A"] }), row({ id: "empty", kind: "import" }), row({ id: "weekly", kind: "import", interval: "1w", symbols: ["A"] })];
    expect(localMarkets(odd)).toEqual([]);
  });
});

describe("mergeMarkets", () => {
  it("takes the entry of the markets list for a market both know, adds the rest, and lists nothing twice", () => {
    const local = localMarkets([SAMPLE, SPOT_1D]);
    const listed = [{ ...local[0]!, broker_name: "Binance (listed)", currency: "USDT" }, { ...local[0]!, id: "bybit_spot" }];
    const merged = mergeMarkets(local, listed);
    expect(merged.map((market) => market.id)).toEqual(["binance_spot", "bybit_spot", "local:sample_panel"]);
    expect(merged[0]?.currency).toBe("USDT");
    expect(mergeMarkets(local, null)).toEqual(local);
  });
});

describe("exclusive", () => {
  it("keeps a local dataset alone when it is added, and drops it when a broker market is added, with the keys of what left", () => {
    const toLocal = exclusive(universe(["binance_spot", "local:sample_panel"], { include: ["binance_spot:BTCUSDT"] }), universe(["binance_spot"]));
    expect(toLocal.markets).toEqual(["local:sample_panel"]);
    expect(toLocal.include).toEqual([]);
    const toMarket = exclusive(universe(["local:sample_panel", "bybit_spot"], { exclude: ["local:sample_panel:BTCUSDT"] }), universe(["local:sample_panel"]));
    expect(toMarket.markets).toEqual(["bybit_spot"]);
    expect(toMarket.exclude).toEqual([]);
  });

  it("changes nothing when a market is only taken out or the kinds do not mix", () => {
    const one = universe(["binance_spot", "bybit_spot"]);
    expect(exclusive(one, universe(["binance_spot"]))).toBe(one);
    expect(exclusive(universe(["binance_spot"]), one)).toEqual(universe(["binance_spot"]));
  });
});

describe("localRecipe", () => {
  it("is the instruments ticked of the dataset, at its bar size", () => {
    expect(localRecipe(universe(["local:sample_panel"], { exclude: ["local:sample_panel:ETHUSDT"] }), [SAMPLE])).toEqual({ instruments: ["BTCUSDT"], interval: "60m" });
  });

  it("is null for a universe of broker markets, which is sent as a universe", () => {
    expect(localRecipe(universe(["binance_spot"]), [SAMPLE])).toBeNull();
  });

  it("refuses a mix of local and broker data, and a dataset that is not on the PC", () => {
    expect(() => localRecipe(universe(["local:sample_panel", "binance_spot"]), [SAMPLE])).toThrow(/not both/);
    expect(() => localRecipe(universe(["local:gone"]), [SAMPLE])).toThrow(/gone is not on this PC/);
  });
});
