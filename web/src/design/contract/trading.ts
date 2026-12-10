import type { Decimal, ErrorView, IsoTime } from "./common";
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

/** Where an account's own reads stand: each account loads and fails on its own (Spec 16 section 13.4). */
export type AccountRead = "reading" | "read" | "failed" | "not_read";

/** One account. A null figure is one the venue cannot be asked (no session) or did not answer (`read` says which). */
export interface TradingAccount extends AccountHead {
  read: AccountRead;
  /** The reason the account's reads failed: its figures stay null and its row offers Retry. */
  error: ErrorView | null;
  currency: string | null;
  equity: Decimal | null;
  open_orders: number | null;
  positions: number | null;
  /** The newest sent line of the account's order audit. */
  last_order: LastOrder | null;
}

export interface TradingOrder extends Omit<OpenOrder, "venue_order_id"> {
  account: string;
  /** Still on the book: it can be cancelled. */
  open: boolean;
  /** `avg_fill_price`, else `limit_price`, else the price of the order's only fill. */
  price: Decimal | null;
}

/** A position as the venue gives it. No profit and no weight: its prices are in the instrument's quote currency,
 * which nothing names or converts (Spec 16 section 13.4). */
export interface TradingPosition extends AccountPosition {
  account: string;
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

/** What the three views draw: the accounts, and the orders and positions of the accounts read so far. The rows are
 * built from one read of `connectors accounts` and one set of reads for each account, never one read of all of them. */
export interface TradingRows {
  accounts: TradingAccount[];
  orders: TradingOrder[];
  positions: TradingPosition[];
}

/** Which of an account's reads a view needs: Live the snapshot and the orders, Orders the orders and the fills,
 * Positions the snapshot. */
export interface ReadParts {
  snapshot: boolean;
  orders: boolean;
  fills: boolean;
}

/** What one account's reads answered. */
export interface AccountAnswer {
  currency: string | null;
  equity: Decimal | null;
  positions: TradingPosition[] | null;
  /** Open orders first, then the past orders of the audit, newest first. */
  orders: TradingOrder[] | null;
  last_order: LastOrder | null;
}

export interface TradingApi {
  /** `connectors accounts`: every account, read from the PC's own files. */
  accounts: (signal?: AbortSignal) => Promise<AccountHead[]>;
  /** One account's reads, never for an account in status `needs_auth`; a failure rejects for this account only. */
  read: (head: AccountHead, parts: ReadParts, signal?: AbortSignal) => Promise<AccountAnswer>;
  /** `connectors cancel KEY --client-order-id=ID`: sent to the order's venue. */
  cancel: (key: string, clientOrderId: string, signal?: AbortSignal) => Promise<void>;
  /** An account halted from the top bar, the palette or Home: the answer. Returns the stop. */
  onHalted: (listener: (head: AccountHead) => void) => () => void;
}
