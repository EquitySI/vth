import type { DatasetRow } from "../../design/contract/datasets";
import type { BarSize, MarketSymbols, SymbolEntry, Universe } from "../../design/contract/universe";
import { resolveUniverse } from "../universe-shared/resolve";

// What New alpha offers before the markets list has answered: the datasets of this PC, read with `data list --all`, which asks no
// network. A broker market's datasets give its market (the symbols of its list, and which of them each bar size holds); any other
// dataset with symbols (the sample, an imported file, a panel) is offered as a market of its own, "local:<dataset id>". The markets
// list, when it arrives, replaces the entry of a market it knows and adds the rest; nothing is listed twice.

/** The id prefix of a local dataset in a universe; no broker market has it, and the file `alphas new` writes never sees it. */
export const LOCAL_PREFIX = "local:";

/** The bar sizes a data recipe takes (`vector_trading/host/recipe.py`). */
const RECIPE_INTERVALS = ["1m", "5m", "15m", "30m", "60m", "120m", "240m", "1d"];

export const isLocalId = (id: string): boolean => id.startsWith(LOCAL_PREFIX);

const entry = (symbol: string, rank: number): SymbolEntry => ({ symbol, name: symbol, category: null, rank, value_per_day: null });

/** The market a broker's datasets stand for: its listed symbols, then any dataset holds beyond the list. */
function brokerMarkets(rows: readonly DatasetRow[]): MarketSymbols[] {
  const byId = new Map<string, DatasetRow[]>();
  for (const row of rows) {
    if (row.kind === "market" && row.market_id && row.broker && row.type) {
      byId.set(row.market_id, [...(byId.get(row.market_id) ?? []), row]);
    }
  }
  return [...byId.entries()].flatMap(([id, own]): MarketSymbols[] => {
    const first = own[0];
    if (!first || !first.broker || !first.type) {
      return [];
    }
    const held = (bar: BarSize): string[] => own.find((row) => row.interval === bar)?.symbols ?? [];
    const symbols = [...new Set([...own.flatMap((row) => row.listed), ...held("1m"), ...held("1d")])];
    return symbols.length === 0
      ? []
      : [
          {
            id,
            broker: first.broker,
            broker_name: first.broker_name ?? first.broker,
            type: first.type,
            currency: "",
            symbols: symbols.map((symbol, place) => entry(symbol, place + 1)),
            default_count: symbols.length,
            added: [],
            removed: [],
            changed: null,
            downloaded: { "1m": held("1m"), "1d": held("1d") },
          },
        ];
  });
}

/** A dataset that is not a broker market's, as a market of its own: every symbol it holds is held. */
function panelMarkets(rows: readonly DatasetRow[]): MarketSymbols[] {
  return rows
    .filter((row) => row.kind !== "market" && row.valid && row.symbols.length > 0 && RECIPE_INTERVALS.includes(row.interval))
    .map((row) => ({
      id: `${LOCAL_PREFIX}${row.id}`,
      broker: "local",
      broker_name: `${row.id} (local dataset)`,
      type: "spot",
      currency: "",
      symbols: row.symbols.map((symbol, place) => entry(symbol, place + 1)),
      default_count: row.symbols.length,
      added: [],
      removed: [],
      changed: null,
      downloaded: { "1m": row.symbols, "1d": row.symbols },
    }));
}

/** The markets the datasets of this PC make: the broker markets, then the datasets that belong to none. */
export const localMarkets = (rows: readonly DatasetRow[]): MarketSymbols[] => [...brokerMarkets(rows), ...panelMarkets(rows)];

/** The markets list over the local ones: a market it knows takes the place of the local entry, the rest stay. */
export function mergeMarkets(local: readonly MarketSymbols[], listed: readonly MarketSymbols[] | null): MarketSymbols[] {
  if (listed === null) {
    return [...local];
  }
  const known = new Set(listed.map((market) => market.id));
  return [...listed, ...local.filter((market) => !known.has(market.id))];
}

const marketOfKey = (key: string): string => key.slice(0, key.lastIndexOf(":"));

/** A universe over a local dataset holds that dataset alone, and a universe over broker markets holds no local one: an alpha reads
 * either a universe or a list of instruments, never both. The one added last wins; the keys of a market left out go with it. */
export function exclusive(next: Universe, before: Universe): Universe {
  const added = next.markets.filter((id) => !before.markets.includes(id)).at(-1);
  if (added === undefined) {
    return next;
  }
  const markets = isLocalId(added) ? [added] : next.markets.filter((id) => !isLocalId(id));
  if (markets.length === next.markets.length) {
    return next;
  }
  const kept = (key: string) => markets.includes(marketOfKey(key));
  return { ...next, markets, include: next.include.filter(kept), exclude: next.exclude.filter(kept) };
}

/** The data recipe of an alpha over a local dataset: the symbols ticked, at the bar size of the dataset. `null` when the universe
 * holds no local dataset and is sent as a universe. */
export function localRecipe(universe: Universe, rows: readonly DatasetRow[]): { instruments: string[]; interval: string } | null {
  const ids = universe.markets.filter(isLocalId);
  if (ids.length === 0) {
    return null;
  }
  const [id] = ids;
  if (ids.length > 1 || ids.length !== universe.markets.length || id === undefined) {
    throw new Error("Pick one local dataset, or markets of a broker, not both.");
  }
  const dataset = rows.find((row) => `${LOCAL_PREFIX}${row.id}` === id);
  const market = panelMarkets(rows).find((candidate) => candidate.id === id);
  if (!dataset || !market) {
    throw new Error(`The local dataset ${id.slice(LOCAL_PREFIX.length)} is not on this PC any more.`);
  }
  const chosen = resolveUniverse(universe, [market]).chosen;
  return { instruments: chosen.map((row) => row.entry.symbol), interval: dataset.interval };
}
