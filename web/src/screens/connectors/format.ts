import type { AccountRow, ConnectorInfo } from "../../design/contract/connectors";
import { EMPTY, formatCount, formatDecimalString } from "../shared/format";

// How accounts and connectors read. Money is a string and stays as given: only thousands separators.

export function money(value: string | null, currency: string | null): string {
  return value === null ? EMPTY : `${formatDecimalString(value)}${currency ? ` ${currency}` : ""}`;
}

/** "Order 500 USDT" and "Day 5,000 USDT, 20 orders": the two lines of an account's limits. */
export function limitLines(account: Pick<AccountRow, "caps_currency" | "max_order_value" | "max_notional_per_day" | "max_orders_per_day">): string[] {
  const { caps_currency: currency } = account;
  if (account.max_order_value === null && account.max_notional_per_day === null && account.max_orders_per_day === null) {
    return ["No limits set"];
  }
  const day = [
    account.max_notional_per_day === null ? null : money(account.max_notional_per_day, currency),
    account.max_orders_per_day === null ? null : `${formatCount(account.max_orders_per_day)} orders`,
  ].filter((part): part is string => part !== null);
  return [
    account.max_order_value === null ? "No order limit" : `Order ${money(account.max_order_value, currency)}`,
    day.length === 0 ? "No daily limit" : `Day ${day.join(", ")}`,
  ];
}

export function connectorName(connectors: readonly ConnectorInfo[], id: string): string {
  return connectors.find((connector) => connector.id === id)?.name ?? id;
}

export function venueCount(accounts: readonly AccountRow[], connectors: readonly ConnectorInfo[]): number {
  return new Set(accounts.map((account) => connectors.find((connector) => connector.id === account.connector)?.venue ?? account.connector)).size;
}

export function orderTypes(connector: ConnectorInfo): string {
  return connector.capabilities.order_types.map((type) => (type === "MARKET" ? "Market" : "Limit")).join(", ");
}
