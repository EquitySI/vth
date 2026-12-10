import type { Decimal, IsoTime } from "./common";
import type { AccountFill, AccountHead, OpenOrder } from "./connectors";

// The data of the Order ticket (Spec 16 section 18.20, S-20, PC only): `connectors instruments`, then
// `connectors submit`, which is a dry run unless the call carries `--live`, and `connectors cancel`.
// Money, quantities and prices are Decimal strings, shown as given and never re-rounded (D5 of Spec 33).
// The checks, the caps and the valuation are the service's (D8, D10 of Spec 33): the ticket shows what the
// service answered and never works a limit out itself.

export type OrderSide = "BUY" | "SELL";
export type OrderType = "MARKET" | "LIMIT";

/** One row of `connectors instruments KEY --search Q` (`vt.connectors.instruments.v1`, Spec 33 section 3). */
export interface Instrument {
  symbol: string;
  base: string;
  quote: string;
  kind: string;
  market: string;
  tick_size: Decimal;
  step_size: Decimal;
  min_qty: Decimal;
  max_qty: Decimal;
  min_notional: Decimal;
}

/** The `instrument` of the ticket view: what an order of this symbol must respect. */
export type InstrumentLimits = Pick<Instrument, "tick_size" | "step_size" | "min_qty" | "max_qty" | "min_notional" | "quote">;

/** What the person fills in. `client_order_id` is chosen by the caller (D9): one id, one order, ever. */
export interface OrderDraft {
  symbol: string;
  side: OrderSide;
  type: OrderType;
  qty: Decimal;
  /** Null for a MARKET order: it has no limit price. */
  limit_price: Decimal | null;
  client_order_id: string;
}

export interface OrderProblem {
  field: string;
  message: string;
}

/** The price the service valued the order at (D8): the limit, the touch, or the caller's floor. */
export type PriceSource = "limit" | "bid" | "ask" | "reference_price";

export interface RiskCheck {
  /** `caps_currency`, `valuation`, `min_notional`, `max_order_value`, `max_orders_per_day`, `max_notional_per_day`, `live_enabled`. */
  name: string;
  ok: boolean;
  detail: string;
}

export interface DryRun {
  would_submit: boolean;
  /** Violations of the instrument's constraints (D10), each naming its field. */
  problems: OrderProblem[];
  risk: {
    ok: boolean;
    currency: string | null;
    cap: Decimal | null;
    order_value: Decimal | null;
    price_source: PriceSource | null;
    checks: RiskCheck[];
  };
}

/** The `OrderAck` of Spec 33 section 3, as the ticket view's `result` has it. */
export interface OrderResult {
  status: string;
  /** True: the same order was sent before, nothing was sent again (D9). */
  duplicate: boolean;
  venue_order_id: string | null;
}

/** GAP: Spec 16 section 18.20 has no audit line in its view, but every submit and every dry run writes one
 * (Spec 33 D8) and the ticket must show it. The fields are the audit row of `<home>/connectors/<connector>-<account>.orders.jsonl`. */
export interface AuditLine {
  action: "submit" | "cancel";
  client_order_id: string;
  at: IsoTime;
  dry_run: boolean;
  /** True when the order reached the venue. */
  sent: boolean;
  order_value: Decimal | null;
  currency: string | null;
  price_source: PriceSource | null;
  /** The audit file the row was appended to, relative to the home. */
  file: string;
}

/** `connectors submit KEY --order ...` without `--live`. */
export interface DryRunAnswer {
  dry_run: DryRun;
  audit: AuditLine;
}

/** `connectors submit KEY --order ... --live`, only after the person confirmed the dry run's result. */
export interface SubmitAnswer {
  result: OrderResult;
  audit: AuditLine;
}

/** GAP: Spec 33 gives `connectors cancel` no answer shape in Spec 16; this is its order and its audit row. */
export interface CancelAnswer {
  client_order_id: string;
  status: string;
  audit: AuditLine;
}

/** The view of Spec 16 section 18.20, as the screen holds it while the person works. */
export interface OrderTicketView {
  key: string;
  symbol: string;
  side: OrderSide;
  type: OrderType;
  qty: Decimal;
  limit_price: Decimal | null;
  client_order_id: string;
  instrument: InstrumentLimits | null;
  dry_run: DryRun | null;
  result: OrderResult | null;
}

export type OrdersEvent =
  | {
      type: "order_filled";
      /** The open order that left the book. */
      client_order_id: string;
      fill: AccountFill;
    }
  | { type: "status"; head: AccountHead };

/** A refusal is an `ApiError`: its `code` is the guard's (`ORDER_CONSTRAINT`, `CONNECTOR_HALTED`, ...) and
 * `problems[0].field` names the cap or the field (Spec 33 D8). */
export interface OrdersApi {
  /** The account row: its mode, status, session and caps decide what the ticket allows. */
  account: (key: string, signal?: AbortSignal) => Promise<AccountHead>;
  /** `connectors instruments KEY --search Q`. */
  instruments: (key: string, query: string, signal?: AbortSignal) => Promise<Instrument[]>;
  /** `connectors orders KEY --open`: the orders that can be cancelled. */
  openOrders: (key: string, signal?: AbortSignal) => Promise<OpenOrder[]>;
  dryRun: (key: string, order: OrderDraft, signal?: AbortSignal) => Promise<DryRunAnswer>;
  /** Sends the order. The service checks everything again under its lock: a dry run that passed does not promise it. */
  submit: (key: string, order: OrderDraft, signal?: AbortSignal) => Promise<SubmitAnswer>;
  cancel: (key: string, clientOrderId: string, signal?: AbortSignal) => Promise<CancelAnswer>;
  /** Live changes while the ticket is open: an order fills, the account is halted from another device. Returns the stop. */
  subscribe: (key: string, onEvent: (event: OrdersEvent) => void) => () => void;
}
