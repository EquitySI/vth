import type { TradingOrder } from "../../design/contract/trading";

// The Orders list: what its filters keep and how its columns sort. The address holds both. Pure, so the list is tested
// without a screen.

export type OrderStateFilter = "all" | "open" | "partial" | "filled" | "cancelled";

export interface OrderFilters {
  account: string;
  state: OrderStateFilter;
  /** The search: a part of a symbol or of a client order id, in any case. */
  symbol: string;
  /** MARKET or LIMIT; empty is every type. */
  type: string;
  /** A column id; a leading "-" is descending; empty is the book's own order (open ones first, newest first). */
  sort: string;
}

export const NO_ORDER_FILTERS: OrderFilters = { account: "", state: "all", symbol: "", type: "", sort: "" };
export const ORDER_PAGE = 100;

/** The types the app sends. The design's ATO and ATC are parent orders of the execution engine, which no command serves. */
export const ORDER_TYPES = ["MARKET", "LIMIT"] as const;
export const ORDER_STATES: readonly OrderStateFilter[] = ["all", "open", "partial", "filled", "cancelled"];

/** An order is told by its account and its client order id: two accounts may use the same id. */
export const orderKey = (order: Pick<TradingOrder, "account" | "client_order_id">): string => `${order.account}/${order.client_order_id}`;

const STATUS_OF: Record<Exclude<OrderStateFilter, "all" | "open">, string> = { partial: "PARTIALLY_FILLED", filled: "FILLED", cancelled: "CANCELED" };

export function filterOrders(orders: readonly TradingOrder[], { account, state, symbol, type }: OrderFilters): TradingOrder[] {
  const text = symbol.trim().toUpperCase();
  return orders.filter(
    (order) =>
      (account === "" || order.account === account) &&
      (type === "" || order.type === type) &&
      (state === "all" || (state === "open" ? order.open : order.status === STATUS_OF[state])) &&
      (order.symbol.toUpperCase().includes(text) || order.client_order_id.toUpperCase().includes(text)),
  );
}

export type OrderColumn = "time" | "price" | "filled" | "target";

const NUMBER_OF: Record<OrderColumn, (order: TradingOrder) => number> = {
  time: (order) => Date.parse(order.updated_at),
  price: (order) => (order.price === null ? Number.NaN : Number(order.price)),
  filled: (order) => Number(order.filled_qty),
  target: (order) => Number(order.qty),
};

export const sortKey = (sort: string): string => sort.replace(/^-/, "");
export const sortAsc = (sort: string): boolean => sort !== "" && !sort.startsWith("-");

/** The next sort after a press on a column: largest first, then smallest first, then the book's own order. */
export function nextSort(sort: string, column: string): string {
  if (sortKey(sort) !== column) {
    return `-${column}`;
  }
  return sortAsc(sort) ? "" : column;
}

/** A sort the address may hold: one of the columns, either way; anything else is the book's own order. */
export function sortOf(text: string): string {
  return (Object.keys(NUMBER_OF) as string[]).includes(sortKey(text)) ? text : "";
}

/** A row with no figure (a market order not filled yet has no price) goes last, either way. */
export function sortOrders(orders: readonly TradingOrder[], sort: string): TradingOrder[] {
  const read = NUMBER_OF[sortKey(sort) as OrderColumn] as ((order: TradingOrder) => number) | undefined;
  if (!read) {
    return [...orders];
  }
  const sign = sortAsc(sort) ? 1 : -1;
  return [...orders].sort((a, b) => {
    const x = read(a);
    const y = read(b);
    if (Number.isNaN(x) || Number.isNaN(y)) {
      return Number.isNaN(x) ? (Number.isNaN(y) ? 0 : 1) : -1;
    }
    return (x - y) * sign;
  });
}

/** How far an order has filled, 0 to 1. */
export function filledShare(order: Pick<TradingOrder, "filled_qty" | "qty">): number {
  const target = Number(order.qty);
  return target > 0 ? Math.min(1, Number(order.filled_qty) / target) : 0;
}
