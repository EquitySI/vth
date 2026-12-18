// Host API 3, the read-only view of a connected broker account (PLG-25, the accepted plan's addendum 2 answer 4): the
// permission `broker.read`, which needs an empty `connect`. The plugin's frame has no token: it asks the host page,
// which asks core. There is NO method that submits, cancels or amends an order and none that reads a credential; the
// screens draw no button that acts. Decimals are strings, exactly as core sends them; the screen formats them.
//
// Limits (answer 4): one call per second per plugin, a hidden tab pauses the subscription, a `LIVE` account puts the
// banner "LIVE account, read only" at the top of the tab, a subscription's `interval_ms` is 2,000 or more.
//
// GAP (PLG-25, vth#782): the plan gives the shape of an order and a position but not of a fill. This design assumes a
// fill is `{symbol, side, qty, price, at}` with the same decimal strings, and that `fills` holds the newest 200 first.
// GAP (PLG-25, vth#782): the plan does not say what a `snapshot` has for the money. This design assumes `cash` is one
// decimal string in the account's currency (VND for DNSE), and that the snapshot has no mark price, so no unrealised
// profit and loss: the screens do not draw one.
// GAP (PLG-25, vth#782): the plan gives `status` of an order as a string without its values. This design assumes
// `NEW`, `PARTIALLY_FILLED` and `PENDING`, because an order that is filled or cancelled is not open.
// GAP (PLG-25, vth#782): the plan does not say how a plugin learns that the connector is down or that the call limit
// was hit. This design assumes the host answers an error with a `code` (`PERMISSION`, `UNAVAILABLE`, `RATE_LIMITED`)
// and keeps sending the last snapshot with its `at`, so the plugin can say "Updated 40 s ago, retrying".

export type BrokerEnvironment = "SANDBOX" | "LIVE";

/** One connected account. `account_id` is an opaque alias the host makes up: it is never the broker's account number. */
export interface BrokerAccount {
  account_id: string;
  /** The connector's id in core, `dnse` here. */
  connector: string;
  environment: BrokerEnvironment;
  /** What the person called the connection. */
  name: string;
}

export interface BrokerPosition {
  symbol: string;
  /** A decimal string: whole contracts or shares, kept as a string with the others. */
  qty: string;
  avg_price: string;
}

export type OrderSide = "BUY" | "SELL";
export type OrderType = "LIMIT" | "MARKET";
export type OpenOrderStatus = "NEW" | "PARTIALLY_FILLED" | "PENDING";

export interface BrokerOrder {
  client_order_id: string;
  symbol: string;
  side: OrderSide;
  type: OrderType;
  qty: string;
  filled: string;
  /** Null for a market order. */
  price: string | null;
  status: OpenOrderStatus;
  /** UTC ISO time. */
  at: string;
}

/** The shape of a fill is a GAP (see the top of the file). */
export interface BrokerFill {
  symbol: string;
  side: OrderSide;
  qty: string;
  price: string;
  at: string;
}

export interface BrokerSnapshot {
  /** UTC ISO time of the reading. */
  at: string;
  cash: string;
  positions: BrokerPosition[];
  open_orders: BrokerOrder[];
  /** At most 200, newest first. */
  fills: BrokerFill[];
}

/** The best bid and ask. Null from `quote` when the connector cannot prove a touch: never a zero. */
export interface BrokerQuote {
  bid: string;
  ask: string;
  bid_size: string;
  ask_size: string;
  at: string;
}

/** What `vth.broker.subscribe` sends: the whole snapshot each time, as a `broker` event. */
export interface BrokerEvent {
  type: "broker";
  account_id: string;
  snapshot: BrokerSnapshot;
}

export type BrokerErrorCode = "PERMISSION" | "UNAVAILABLE" | "RATE_LIMITED";

export const BROKER_LIMITS = {
  /** Calls per second a plugin may make. */
  calls_per_second: 1,
  /** The shortest `interval_ms` of a subscription. */
  min_interval_ms: 2000,
  /** Fills in a snapshot. */
  max_fills: 200,
} as const;

/** Every method the host gives a plugin under `vth.broker`. The list is the whole surface: a method that acts is not
 * on it and the contract test fails if one is added. */
export const BROKER_METHODS = ["accounts", "snapshot", "quote", "subscribe"] as const;
export type BrokerMethod = (typeof BROKER_METHODS)[number];

export interface BrokerReadApi {
  /** `vth.broker.accounts()` */
  accounts(): Promise<BrokerAccount[]>;
  /** `vth.broker.snapshot({account_id})` */
  snapshot(request: { account_id: string }): Promise<BrokerSnapshot>;
  /** `vth.broker.quote({account_id, symbol})`: null when the connector cannot prove a touch. */
  quote(request: { account_id: string; symbol: string }): Promise<BrokerQuote | null>;
  /** `vth.broker.subscribe({account_id, interval_ms})`: returns the call that stops it. */
  subscribe(request: { account_id: string; interval_ms: number }, onEvent: (event: BrokerEvent) => void): () => void;
}
