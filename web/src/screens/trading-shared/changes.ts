import type { Decimal } from "../../design/contract/common";
import type { AccountAnswer, TradingOrder, TradingPosition } from "../../design/contract/trading";
import { sumDecimals } from "../../api/trading";

// What a second read of an account changed, so a table can mark those rows until the account is read again: an order
// whose filled quantity or status moved, a position whose quantity or mark moved. An order that filled more is also a
// fill notice. A row that is new or gone is not a change: only a row the person already saw can have moved.

export const orderRowKey = (order: Pick<TradingOrder, "account" | "client_order_id">): string => `${order.account}/${order.client_order_id}`;
export const positionRowKey = (position: Pick<TradingPosition, "account" | "symbol">): string => `${position.account}/${position.symbol}`;

/** An order that filled more between two reads: what the fill notice says. */
export interface FillNote {
  /** The order's row key. */
  key: string;
  account: string;
  symbol: string;
  side: "BUY" | "SELL";
  /** The quantity filled so far, and the quantity asked for. */
  filled: Decimal;
  qty: Decimal;
  price: Decimal | null;
  status: string;
}

export interface Changes {
  rows: ReadonlySet<string>;
  fills: readonly FillNote[];
}

export const NO_CHANGES: Changes = { rows: new Set(), fills: [] };

const negate = (value: Decimal): Decimal => (value.startsWith("-") ? value.slice(1) : `-${value}`);

/** Whether `a` is more than `b`, exactly; a value that is not a plain decimal is never more. */
export function moreThan(a: Decimal, b: Decimal): boolean {
  try {
    const difference = sumDecimals([a, negate(b)]);
    return !difference.startsWith("-") && /[1-9]/.test(difference);
  } catch {
    return false;
  }
}

export function changesOf(before: AccountAnswer | null, after: AccountAnswer): Changes {
  if (!before) {
    return NO_CHANGES;
  }
  const rows = new Set<string>();
  const fills: FillNote[] = [];
  const orders = new Map((before.orders ?? []).map((order) => [orderRowKey(order), order]));
  for (const order of after.orders ?? []) {
    const key = orderRowKey(order);
    const was = orders.get(key);
    if (!was || (was.filled_qty === order.filled_qty && was.status === order.status)) {
      continue;
    }
    rows.add(key);
    if (moreThan(order.filled_qty, was.filled_qty)) {
      fills.push({ key, account: order.account, symbol: order.symbol, side: order.side, filled: order.filled_qty, qty: order.qty, price: order.price, status: order.status });
    }
  }
  const positions = new Map((before.positions ?? []).map((position) => [positionRowKey(position), `${position.qty}|${position.market_price}`]));
  for (const position of after.positions ?? []) {
    const key = positionRowKey(position);
    const was = positions.get(key);
    if (was !== undefined && was !== `${position.qty}|${position.market_price}`) {
      rows.add(key);
    }
  }
  return rows.size === 0 ? NO_CHANGES : { rows, fills };
}

/** The changes of every account together. */
export function mergeChanges(list: readonly Changes[]): Changes {
  const rows = new Set(list.flatMap((changes) => [...changes.rows]));
  const fills = list.flatMap((changes) => changes.fills);
  return rows.size === 0 ? NO_CHANGES : { rows, fills };
}
