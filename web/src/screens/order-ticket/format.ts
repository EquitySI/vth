import type { Environment } from "../../design/contract/connectors";
import type { Instrument, OrderSide, OrderType, PriceSource } from "../../design/contract/orders";
import { EMPTY, formatDecimalString } from "../shared/format";

// How an order reads. Amounts are the strings the service sent, with thousands separators and nothing re-rounded; a
// number and its unit are joined by a no-break space so they never part at the end of a line.

const NBSP = " ";

export function withUnit(value: string | null | undefined, unit: string | null | undefined): string {
  if (value === null || value === undefined || value === "") {
    return EMPTY;
  }
  return unit ? `${formatDecimalString(value)}${NBSP}${unit}` : formatDecimalString(value);
}

/** The mode, always in words: the money at stake is never left to a colour or a badge alone. */
export function modeLine(environment: Environment): string {
  return environment === "LIVE" ? "Live: real money" : "Sandbox: test money";
}

export function sideWord(side: OrderSide): string {
  return side === "BUY" ? "Buy" : "Sell";
}

export function typeWord(type: OrderType): string {
  return type === "LIMIT" ? "Limit" : "Market";
}

export const SOURCE_WORDS: Record<PriceSource, string> = {
  limit: "the limit price",
  bid: "the best bid",
  ask: "the best ask",
  reference_price: "the reference price",
};

const CHECK_LABEL: Record<string, string> = {
  live_enabled: "Trading enabled",
  caps_currency: "Caps currency",
  valuation: "Valuation",
  min_notional: "Smallest value",
  max_order_value: "Largest order",
  max_orders_per_day: "Orders today",
  max_notional_per_day: "Value today",
  send_journal: "Send journal",
};

export function checkLabel(name: string): string {
  return CHECK_LABEL[name] ?? name;
}

/** "Buy 0.00050 BTCUSDT at 96,000.00 USDT" */
export function orderLine(order: { side: OrderSide; type: OrderType; qty: string; symbol: string; limit_price: string | null }, quote: string | null): string {
  const price = order.type === "LIMIT" && order.limit_price ? ` at ${withUnit(order.limit_price, quote)}` : " at the market";
  return `${sideWord(order.side)} ${formatDecimalString(order.qty)} ${order.symbol}${price}`;
}

/** "Step 0.00001, minimum 0.00001, maximum 9,000" */
export function quantityHint(instrument: Instrument | null): string | undefined {
  return instrument
    ? `Step ${instrument.step_size}, minimum ${instrument.min_qty}, maximum ${formatDecimalString(instrument.max_qty)}`
    : undefined;
}

/** "Tick 0.01. Smallest value 5 USDT." */
export function priceHint(instrument: Instrument | null): string | undefined {
  return instrument ? `Tick ${instrument.tick_size}. Smallest value ${withUnit(instrument.min_notional, instrument.quote)}.` : undefined;
}

/** What the app says in place of the ticket: orders are entered at the PC only. */
export const ORDER_ON_THE_PC =
  "Orders are entered at the PC, where the account's keys and limits are. The app shows an account's orders and fills and can halt it, but it sends and cancels nothing.";
