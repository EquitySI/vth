import { sumByCurrency, sumDecimals, type SymbolPosition } from "../../api/trading";
import type { UnknownFigures } from "../../design/contract/connectors";
import type { TradingAccount, TradingPosition } from "../../design/contract/trading";
import { wholeSums, type CurrencySum } from "../trading-shared/words";

// The Positions table: what its filters keep, the rows grouped by account or summed by symbol, and how its columns
// sort. The address holds the filters. By account is each account's snapshot; by symbol is `connectors positions --by
// symbol`, which sums by symbol and currency on the server, with each account's own position under it from the
// snapshots. Money of two currencies is never added: a symbol held in two is one row that says so and has no value.
// Pure, so the table is tested without a screen.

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

export function filterSymbols(rows: readonly SymbolRow[], filters: PositionFilters): SymbolRow[] {
  return rows.filter((row) => (filters.account === "" || row.accounts.includes(filters.account)) && kept(row.symbol, row.qty, filters));
}

// ---------------------------------------------------------------------------------------------------------- by symbol

/** One symbol over every account that holds it. */
export interface SymbolRow {
  symbol: string;
  /** The currencies it is held in; more than one has no average price and no value. */
  currencies: string[];
  /** The currency of the value, when there is one. */
  currency: string | null;
  qty: string;
  avg_price: string | null;
  market_value: string | null;
  /** The newest mark of its accounts and their profit, when it is held in one currency (Spec 33 section 10.3). */
  market_price: string | null;
  mark_at: string | null;
  unrealized_pnl: string | null;
  unknown: UnknownFigures | undefined;
  accounts: string[];
}

/** A decimal without an exponent, exact: the PC writes a zero of eight places as "0E-8". */
export function plainDecimal(text: string): string {
  const match = /^(-?)(\d+)(?:\.(\d+))?[eE]([+-]?\d+)$/.exec(text.trim());
  if (!match) {
    return text.trim();
  }
  const [, sign = "", whole = "", fraction = "", exponent = "0"] = match;
  const digits = `${whole}${fraction}`;
  const point = whole.length + Number(exponent);
  const padded = point <= 0 ? `${"0".repeat(1 - point)}${digits}` : digits.padEnd(point, "0");
  const at = Math.max(point, 1);
  return `${sign}${padded.slice(0, at)}${padded.length > at ? `.${padded.slice(at)}` : ""}`;
}

/** The server's rows, which are one for each symbol and currency, as one row for each symbol. */
export function symbolsOf(rows: readonly SymbolPosition[]): SymbolRow[] {
  const groups = new Map<string, SymbolPosition[]>();
  for (const row of rows) {
    groups.set(row.symbol, [...(groups.get(row.symbol) ?? []), row]);
  }
  return [...groups].map(([symbol, held]) => {
    const [first] = held;
    const one = held.length === 1 && first ? first : null;
    return {
      symbol,
      currencies: held.map((row) => row.currency ?? "").filter(Boolean),
      currency: one?.currency ?? null,
      qty: one ? one.qty : sumDecimals(held.map((row) => plainDecimal(row.qty))),
      avg_price: one?.avg_price ?? null,
      market_value: one?.market_value ?? null,
      market_price: one?.market_price ?? null,
      mark_at: one?.mark_at ?? null,
      unrealized_pnl: one?.unrealized_pnl ?? null,
      unknown: one?.unknown,
      accounts: [...new Set(held.flatMap((row) => row.accounts))].sort(),
    };
  });
}

export const isMixed = (row: Pick<SymbolRow, "currencies">): boolean => row.currencies.length > 1;

export interface Total {
  currency: string;
  total: string;
}

/** The value of the positions, one total for each currency, in the currency of the account that holds each. None when a
 * venue gave no value, or one that is no decimal: a partial sum would read as the whole. */
export function valueTotals(positions: readonly TradingPosition[], accounts: readonly TradingAccount[]): Total[] {
  if (positions.some((position) => !/^-?\d+(\.\d+)?$/.test(plainDecimal(position.market_value ?? "")))) {
    return [];
  }
  const currencyOf = new Map(accounts.map((account) => [account.key, account.currency]));
  return sumByCurrency(
    positions,
    (position) => plainDecimal(position.market_value ?? ""),
    (position) => currencyOf.get(position.account) ?? null,
  );
}

/** The unrealized profit of the positions, one figure for each currency; null with its reason when a part is null. */
export function pnlTotals(positions: readonly TradingPosition[], accounts: readonly TradingAccount[]): CurrencySum[] {
  const currencyOf = new Map(accounts.map((account) => [account.key, account.currency]));
  return wholeSums(
    positions,
    (position) => ({ value: position.unrealized_pnl, why: position.unknown?.unrealized_pnl }),
    (position) => currencyOf.get(position.account) ?? null,
  );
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
const ofSymbol = (row: SymbolRow): Figures => ({ symbol: row.symbol, qty: row.qty, avg: row.avg_price, mark: row.market_price, value: row.market_value, accounts: row.accounts.length });

export const sortPositions = (positions: readonly TradingPosition[], sort: string): TradingPosition[] => sorted(positions, ofPosition, sort);
export const sortSymbols = (rows: readonly SymbolRow[], sort: string): SymbolRow[] => sorted(rows, ofSymbol, sort);

// ---------------------------------------------------------------------------------------------------------- the rows

export type PositionRow =
  | { kind: "group"; key: string; account: TradingAccount; positions: TradingPosition[]; value: Total[]; pnl: CurrencySum[]; open: boolean }
  | { kind: "position"; key: string; position: TradingPosition }
  | { kind: "symbol"; key: string; row: SymbolRow; positions: TradingPosition[]; open: boolean }
  /** `position` is null while the account's own snapshot is not read. */
  | { kind: "child"; key: string; account: string; currency: string | null; symbol: string; position: TradingPosition | null };

export const groupKey = (account: string): string => `g:${account}`;
export const symbolKey = (row: Pick<SymbolRow, "symbol">): string => `s:${row.symbol}`;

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
      { kind: "group", key: groupKey(account.key), account, positions: own, value: valueTotals(own, accounts), pnl: pnlTotals(own, accounts), open },
      ...(open ? own.map((position): PositionRow => ({ kind: "position", key: `p:${position.account}/${position.symbol}`, position })) : []),
    ];
  });
}

/** One row for each symbol, A to Z by default; its accounts are closed until the person opens them, each with its own
 * position. */
export function symbolRows(
  rows: readonly SymbolRow[],
  positions: readonly TradingPosition[],
  accounts: readonly TradingAccount[],
  sort: string,
  toggled: ReadonlySet<string>,
): PositionRow[] {
  const ordered = sort === "" ? [...rows].sort((a, b) => a.symbol.localeCompare(b.symbol)) : sortSymbols(rows, sort);
  return ordered.flatMap((row): PositionRow[] => {
    const key = symbolKey(row);
    const open = toggled.has(key);
    const held = positions.filter((position) => position.symbol === row.symbol && row.accounts.includes(position.account));
    const childOf = (account: string): PositionRow => ({
      kind: "child",
      key: `c:${key}/${account}`,
      account,
      currency: accounts.find((item) => item.key === account)?.currency ?? null,
      symbol: row.symbol,
      position: held.find((position) => position.account === account) ?? null,
    });
    return [{ kind: "symbol", key, row, positions: held, open }, ...(open ? row.accounts.map(childOf) : [])];
  });
}
