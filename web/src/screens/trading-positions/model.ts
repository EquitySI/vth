import type { PositionsBySymbol, SymbolPosition } from "../../api/trading";
import type { TradingAccount, TradingPosition } from "../../design/contract/trading";

// The Positions table: what its filters keep, the rows grouped by account or summed by symbol, and how its columns
// sort. The address holds the filters. By account reads each account's snapshot; by symbol is `connectors positions
// --by symbol`, which sums by symbol and currency on the server and never adds two currencies. Pure, so the table is
// tested without a screen.

export type PositionsBy = "account" | "symbol";

export interface PositionFilters {
  by: PositionsBy;
  account: string;
  /** The search: part of a symbol, in any case. */
  symbol: string;
  /** "long", "short" or empty for both. */
  side: string;
  /** A column id; a leading "-" is descending; empty is the view's own order. */
  sort: string;
}

export const NO_POSITION_FILTERS: PositionFilters = { by: "account", account: "", symbol: "", side: "", sort: "" };

export const sideOf = (qty: string): "long" | "short" => (qty.trim().startsWith("-") ? "short" : "long");

const kept = (symbol: string, qty: string, { symbol: text, side }: PositionFilters): boolean =>
  (side === "" || sideOf(qty) === side) && symbol.toUpperCase().includes(text.trim().toUpperCase());

export function filterPositions(positions: readonly TradingPosition[], filters: PositionFilters): TradingPosition[] {
  return positions.filter((position) => (filters.account === "" || position.account === filters.account) && kept(position.symbol, position.qty, filters));
}

export function filterSymbols(rows: readonly SymbolPosition[], filters: PositionFilters): SymbolPosition[] {
  return rows.filter((row) => (filters.account === "" || row.accounts.includes(filters.account)) && kept(row.symbol, row.qty, filters));
}

// ---------------------------------------------------------------------------------------------------------- sorting

export type PositionColumn = "symbol" | "qty" | "avg" | "mark" | "value" | "accounts";

interface Figures {
  symbol: string;
  qty: string;
  avg: string | null;
  mark: string | null;
  value: string | null;
  accounts: number;
}

const NUMBER_OF: Record<Exclude<PositionColumn, "symbol">, (row: Figures) => number> = {
  qty: (row) => Number(row.qty),
  avg: (row) => (row.avg === null ? Number.NaN : Number(row.avg)),
  mark: (row) => (row.mark === null ? Number.NaN : Number(row.mark)),
  value: (row) => (row.value === null ? Number.NaN : Number(row.value)),
  accounts: (row) => row.accounts,
};

export const sortKey = (sort: string): string => sort.replace(/^-/, "");
export const sortAsc = (sort: string): boolean => sort !== "" && !sort.startsWith("-");

/** A sort the address may hold: one of the columns, either way; anything else is the view's own order. */
export const sortOf = (text: string): string => (sortKey(text) === "symbol" || sortKey(text) in NUMBER_OF ? text : "");

/** The next sort after a press on a column: largest first, then smallest first, then the view's own order. A symbol goes
 * A to Z first. */
export function nextSort(sort: string, column: string): string {
  const first = column === "symbol" ? column : `-${column}`;
  const second = column === "symbol" ? `-${column}` : column;
  if (sortKey(sort) !== column) {
    return first;
  }
  return sort === first ? second : "";
}

function sorted<T>(rows: readonly T[], figures: (row: T) => Figures, sort: string): T[] {
  const column = sortKey(sort);
  if (column === "") {
    return [...rows];
  }
  const sign = sortAsc(sort) ? 1 : -1;
  if (column === "symbol") {
    return [...rows].sort((a, b) => figures(a).symbol.localeCompare(figures(b).symbol) * sign);
  }
  const read = NUMBER_OF[column as Exclude<PositionColumn, "symbol">] as ((row: Figures) => number) | undefined;
  if (!read) {
    return [...rows];
  }
  // A row with no figure (a sum a venue did not give) goes last, either way.
  return [...rows].sort((a, b) => {
    const x = read(figures(a));
    const y = read(figures(b));
    if (Number.isNaN(x) || Number.isNaN(y)) {
      return Number.isNaN(x) ? (Number.isNaN(y) ? 0 : 1) : -1;
    }
    return (x - y) * sign;
  });
}

const ofPosition = (p: TradingPosition): Figures => ({ symbol: p.symbol, qty: p.qty, avg: p.avg_price, mark: p.market_price, value: p.market_value, accounts: 1 });
const ofSymbol = (row: SymbolPosition): Figures => ({ symbol: row.symbol, qty: row.qty, avg: row.avg_price, mark: null, value: row.market_value, accounts: row.accounts.length });

export const sortPositions = (positions: readonly TradingPosition[], sort: string): TradingPosition[] => sorted(positions, ofPosition, sort);
export const sortSymbols = (rows: readonly SymbolPosition[], sort: string): SymbolPosition[] => sorted(rows, ofSymbol, sort);

// ---------------------------------------------------------------------------------------------------------- the rows

export type PositionRow =
  | { kind: "group"; key: string; account: TradingAccount; positions: TradingPosition[]; open: boolean }
  | { kind: "position"; key: string; position: TradingPosition }
  | { kind: "symbol"; key: string; row: SymbolPosition; open: boolean }
  | { kind: "child"; key: string; account: string; symbol: string };

export const groupKey = (account: string): string => `g:${account}`;
/** A symbol in two currencies is two rows: the currency is part of the key. */
export const symbolKey = (row: Pick<SymbolPosition, "symbol" | "currency">): string => `s:${row.symbol}/${row.currency ?? ""}`;

/** One group for each account that holds a position, open until the person closes it (`toggled` holds the keys pressed). */
export function accountRows(accounts: readonly TradingAccount[], positions: readonly TradingPosition[], sort: string, toggled: ReadonlySet<string>): PositionRow[] {
  return accounts.flatMap((account): PositionRow[] => {
    const own = sortPositions(
      positions.filter((position) => position.account === account.key),
      sort,
    );
    if (own.length === 0) {
      return [];
    }
    const open = !toggled.has(groupKey(account.key));
    return [
      { kind: "group", key: groupKey(account.key), account, positions: own, open },
      ...(open ? own.map((position): PositionRow => ({ kind: "position", key: `p:${position.account}/${position.symbol}`, position })) : []),
    ];
  });
}

/** One row for each symbol and currency, A to Z by default; its accounts are closed until the person opens them. */
export function symbolRows(rows: readonly SymbolPosition[], sort: string, toggled: ReadonlySet<string>): PositionRow[] {
  const ordered = sort === "" ? [...rows].sort((a, b) => a.symbol.localeCompare(b.symbol) || (a.currency ?? "").localeCompare(b.currency ?? "")) : sortSymbols(rows, sort);
  return ordered.flatMap((row): PositionRow[] => {
    const key = symbolKey(row);
    const open = toggled.has(key);
    return [
      { kind: "symbol", key, row, open },
      ...(open ? row.accounts.map((account): PositionRow => ({ kind: "child", key: `c:${key}/${account}`, account, symbol: row.symbol })) : []),
    ];
  });
}

/** The symbols held in more than one currency: each currency is its own row, said once above the table. */
export function mixedSymbols(data: PositionsBySymbol): string[] {
  const seen = new Map<string, number>();
  for (const row of data.positions) {
    seen.set(row.symbol, (seen.get(row.symbol) ?? 0) + 1);
  }
  return [...seen].filter(([, count]) => count > 1).map(([symbol]) => symbol);
}
