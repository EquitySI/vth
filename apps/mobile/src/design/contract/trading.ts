import type { Decimal, IsoTime } from "./common";
import type { AccountHead, AccountPosition, OpenOrder } from "./connectors";
import type { PriceSource } from "./orders";

// The data of the live trading views (Live, Orders, Positions, Logs): every account of `connectors accounts`
// with what `connectors account`, `orders` and `fills` say of it (Spec 33), and the audit files of
// `<home>/connectors/<connector>-<account>.orders.jsonl` read together. Money stays a string.

export interface LastOrder {
  at: IsoTime;
  side: "BUY" | "SELL";
  symbol: string;
}

/** One account. A null figure is one the venue cannot be asked: the account has no session. */
export interface TradingAccount extends AccountHead {
  currency: string | null;
  equity: Decimal | null;
  /** GAP: no command gives the profit of the day. */
  profit_today: Decimal | null;
  open_orders: number | null;
  positions: number | null;
  /** GAP: no field has it; it is the newest sent line of the audit file. */
  last_order: LastOrder | null;
}

export interface TradingOrder extends Omit<OpenOrder, "venue_order_id"> {
  account: string;
  /** Still on the book: it can be cancelled. */
  open: boolean;
  /** GAP: `connectors orders` lists open orders only here; a past order's average price is its fill's. */
  price: Decimal | null;
}

export interface TradingPosition extends AccountPosition {
  account: string;
  currency: string;
  /** GAP: unrealised profit; the client can work it out from the average and market prices. */
  profit: Decimal;
  /** GAP: the share of the account's equity, 0 to 1. */
  weight: number;
}

export type LogKind = "sent" | "dry_run" | "refused" | "cancel" | "halt" | "resume" | "switch" | "sign_in";

/** GAP: the audit file holds submits and cancels only (Spec 33 D8); halts, resumes, version switches and
 * sign-ins, and who did each, need one trail the PC can list. */
export interface LogLine {
  id: string;
  at: IsoTime;
  account: string;
  kind: LogKind;
  /** GAP: a person, a device or the version that ran. */
  who: string;
  text: string;
  client_order_id: string | null;
  order_value: Decimal | null;
  currency: string | null;
  price_source: PriceSource | null;
  /** The audit file of the line; null for what no file holds yet. */
  file: string | null;
}

/** The whole of live trading: one read, so no view contradicts another. Newest first. */
export interface TradingBook {
  accounts: TradingAccount[];
  orders: TradingOrder[];
  positions: TradingPosition[];
  logs: LogLine[];
}


export interface TradingApi {
  book: (signal?: AbortSignal) => Promise<TradingBook>;
  /** `connectors halt KEY`: the answer is the book with the account halted. */
  halt: (key: string, signal?: AbortSignal) => Promise<TradingBook>;
  /** `connectors cancel KEY ID`. */
  cancel: (key: string, clientOrderId: string, signal?: AbortSignal) => Promise<TradingBook>;
  /** What changes while a view is open: an order fills, an account is halted elsewhere. Returns the stop. */
  subscribe: (onBook: (book: TradingBook) => void) => () => void;
}
