/** The page side of host API 3 (Spec 41 section 8.7): the reads of a connected broker account, through the gateway.
 *
 *  Only the host page calls `GET /api/v1/broker-read/{accounts,snapshot,quote}`, with the plugin's id; the server checks
 *  the plugin's permission and owner again. A plugin's frame has an opaque origin, no token and an empty `connect`, so
 *  it reaches none of them. The answers go to the frame by `postMessage` and nowhere else. Nothing here sends, changes
 *  or removes an order: these are the only three reads. */
import { readJson } from "./local";

export interface BrokerAccount {
  /** An opaque alias: never the venue's account number or a credential. */
  account_id: string;
  connector: string;
  environment: "SANDBOX" | "LIVE";
  name: string;
}

export interface BrokerSnapshot {
  at: string;
  cash: string;
  positions: { symbol: string; qty: string; avg_price: string }[];
  open_orders: { client_order_id: string; symbol: string; side: string; type: string; qty: string; filled: string; price: string | null; status: string; at: string }[];
  /** The newest fills, at most 200, newest first. */
  fills: { client_order_id: string; symbol: string; side: string; qty: string; price: string; fee: string; fee_currency: string; at: string }[];
}

export interface BrokerQuote {
  bid: string;
  ask: string;
  bid_size: string;
  ask_size: string;
  at: string;
}

/** What the host reads for a plugin that holds `broker.read`. */
export interface BrokerReads {
  accounts: () => Promise<BrokerAccount[]>;
  snapshot: (accountId: string) => Promise<BrokerSnapshot>;
  quote: (accountId: string, symbol: string) => Promise<BrokerQuote | null>;
}

export function gatewayBrokerReads(plugin: string): BrokerReads {
  const query = (extra: Record<string, string>) => new URLSearchParams({ plugin, ...extra }).toString();
  return {
    accounts: () => readJson<BrokerAccount[]>(`/api/v1/broker-read/accounts?${query({})}`),
    snapshot: (accountId) => readJson<BrokerSnapshot>(`/api/v1/broker-read/snapshot?${query({ account_id: accountId })}`),
    quote: (accountId, symbol) => readJson<BrokerQuote | null>(`/api/v1/broker-read/quote?${query({ account_id: accountId, symbol })}`),
  };
}
