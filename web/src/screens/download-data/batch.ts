import type { DownloadBody, DownloadLeg } from "../../api/datasets-types";

// The batch of the download form: symbols staged from several sources, each with the name it gets in the dataset (Spec 27
// section 6d). Pure functions with tests.

/** A symbol staged for a dataset: where it comes from and the name it gets in the dataset. */
export interface BatchRow {
  source: string;
  market: string;
  symbol: string;
  name: string;
  scale: number | null;
}

/** What the download accepts as a new symbol name. */
const NAME_RE = /^[A-Z0-9][A-Z0-9_.-]{0,63}$/;

/** The symbol a row has in the dataset, as the download names it: the vendor symbol stays as it
 *  is, any other name is trimmed and upper-cased. */
export function panelName(row: BatchRow): string {
  const name = row.name.trim();
  return name === row.symbol ? row.symbol : name.toUpperCase();
}

/** `{symbol}_{source}` made into a name the download accepts (`eth:0xAb` → `ETH_0XAB_DEX`). */
export const templateName = (symbol: string, source: string): string =>
  `${symbol}_${source}`.replace(/[^A-Za-z0-9_.-]/g, "_").replace(/^[^A-Za-z0-9]+/, "").toUpperCase().slice(0, 64);

export type BatchProblem = "invalid" | "collision" | null;

/** Per row: an unusable name, a name another row also has, or no problem. */
export function batchProblems(rows: BatchRow[]): BatchProblem[] {
  const names = rows.map(panelName);
  const count = new Map<string, number>();
  for (const n of names) count.set(n, (count.get(n) ?? 0) + 1);
  return rows.map((row, i) => {
    const name = names[i]!;
    if (name !== row.symbol && !NAME_RE.test(name)) return "invalid";
    return count.get(name)! > 1 ? "collision" : null;
  });
}

/** One leg per source, market and scale, in the order of the rows; only renamed symbols are mapped. */
export function batchLegs(rows: BatchRow[]): DownloadLeg[] {
  const legs = new Map<string, DownloadLeg>();
  for (const row of rows) {
    const key = JSON.stringify([row.source, row.market, row.scale]);
    let leg = legs.get(key);
    if (!leg) {
      leg = { source: row.source, market: row.market, symbols: [], ...(row.scale === null ? {} : { scale: row.scale }) };
      legs.set(key, leg);
    }
    leg.symbols.push(row.symbol);
    const name = panelName(row);
    if (name !== row.symbol) leg.symbol_map = { ...leg.symbol_map, [row.symbol]: name };
  }
  return [...legs.values()];
}

/** The source part of a download request: one leg is a single-source download, more are `legs`. */
export function batchRequest(rows: BatchRow[]): Omit<DownloadBody, "dataset_id"> {
  const legs = batchLegs(rows);
  if (legs.length !== 1) return { legs };
  const { scale = null, symbol_map = {}, ...leg } = legs[0]!;
  return { ...leg, symbol_map, scale };
}

