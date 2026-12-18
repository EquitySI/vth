import type { BrokerAccount, OrderSide, OrderType } from "./brokerRead";

// A DESIGN SKETCH for the owner's decision (PLG-25), not a feature: the held card PLG-26. A plugin would post an order intent
// through a new permission, `broker.order`; the HOST page, never the plugin's frame, shows the modal and needs the person's
// click. Nothing here is in the accepted plan. Host API 3 (brokerRead.ts) stays read only.
//
// GAP (PLG-25, vth#782): the plan has no `broker.order`, no intent message and no risk limits of the core's own. This sketch
// assumes `vth.broker.order.intent({account_id, symbol, side, type, qty, price, client_order_id})` that the host turns into a
// modal, a check by the core's limits (per-order size, orders per minute, a kill switch) and, only after the click, one
// submit that the core journals and answers with a journal id.

/** What a plugin posts. Decimals are strings, as everywhere in host API 3. */
export interface OrderIntent {
  /** The plugin that posted it. */
  plugin: string;
  account: BrokerAccount;
  symbol: string;
  side: OrderSide;
  type: OrderType;
  qty: string;
  /** Null for a market order. */
  price: string | null;
  /** The client order id: the core makes it, so one click cannot send twice. */
  client_order_id: string;
}

/** The core's own limits, not the plugin's. */
export interface IntentLimits {
  /** The most contracts one order may have. */
  per_order_max: number;
  orders_this_minute: number;
  per_minute_cap: number;
  /** Seconds until the minute's count lets one more through. */
  retry_in_s: number;
  /** On: no order of any plugin goes out. */
  kill_switch: boolean;
}

export interface IntentCase {
  intent: OrderIntent;
  limits: IntentLimits;
  /** The plugin has `broker.order`. */
  permission: boolean;
  /** The core accepted the order: its journal id. */
  sent: { journal_id: string } | null;
}

/** The three decisions the owner takes, in the order the PR asks them. */
export const OWNER_DECISIONS = ["Sandbox only, or also LIVE", "The per-order limits", "Who may enable the permission"] as const;
