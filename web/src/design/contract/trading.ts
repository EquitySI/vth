import type { Decimal, ErrorView, IsoTime } from "./common";
import type { AccountDay, AccountHead, AccountPosition, OpenOrder } from "./connectors";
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
  /** The trading day; null when it was not read, or the PC gave none. */
  day: AccountDay | null;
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
  /** The PC knows only the id of this order: its symbol, side, type and quantity are not known and are never shown. */
  bare?: true;
}

/** A position as the venue gives it, with the figures of Spec 33 section 10.3. No weight: its prices are in the
 * instrument's quote currency, which nothing names or converts (Spec 16 section 13.4). */
export interface TradingPosition extends AccountPosition {
  account: string;
}

export type LogKind = "sent" | "dry_run" | "refused" | "cancel" | "halt" | "resume" | "switch" | "sign_in";

/** The kinds of the Logs view (Spec 16 section 18.43): `connectors log` gives the first nine, and the rows of
 * `strategies history` are the `switch`. */
export type LogRowKind = LogKind | "enable" | "disable";

/** One row of the account trail, as Spec 16 section 18.43 writes it: an item of `connectors log KEY` (Spec 33 section
 * 14.6) with its account, or a row of `strategies history KEY` as a `switch`. A field the row lacks is null. */
export interface LogRow {
  at: IsoTime;
  account: string;
  kind: LogRowKind;
  /** `user`, `bot:<id>`, `device:<id>`, `live` or `export`; null on a row written before CCR-33-7; for a switch, its
   * `by`. */
  actor: string | null;
  client_order_id: string | null;
  symbol: string | null;
  side: "BUY" | "SELL" | null;
  order_value: Decimal | null;
  currency: string | null;
  price_source: PriceSource | null;
  /** The error code of a refused row, never its message. */
  error: string | null;
  reason: string | null;
}

/** A row of `strategies history`: what the account runs from `effective_from`. */
export interface StrategyChange {
  action: "assign" | "rollback" | "unassign";
  strategy: string | null;
  version: number | null;
  effective_from: IsoTime;
}

/** A row as the screen holds it: `id` tells it from the others of the list, and `change` is set for a `switch`. */
export interface LogEntry extends LogRow {
  id: string;
  change: StrategyChange | null;
}

/** What one account's two reads gave, merged newest first. `total` counts every item of `connectors log`, whatever
 * the limit; `read` is how many of them this read holds. */
export interface AccountLog {
  entries: LogEntry[];
  total: number;
  read: number;
}

/** The names of whoever acted: bots by id, paired devices by id. */
export interface LogNames {
  bots: Record<string, string>;
  devices: Record<string, string>;
}

export interface LogsApi {
  /** `connectors accounts`: every account, read from the PC's own files. */
  accounts: (signal?: AbortSignal) => Promise<AccountHead[]>;
  /** One account's trail: `connectors log KEY --limit N` and `strategies history KEY --limit 100`, merged. Never for an
   * account in status `needs_auth`; a failure rejects for this account only. */
  log: (head: AccountHead, limit: number, signal?: AbortSignal) => Promise<AccountLog>;
  /** `bots list` and `remote devices`, for the names of who acted; an answer that fails gives no names. */
  names: (signal?: AbortSignal) => Promise<LogNames>;
}

/** What the three views draw: the accounts, and the orders and positions of the accounts read so far. The rows are
 * built from one read of `connectors accounts` and one set of reads for each account, never one read of all of them. */
export interface TradingRows {
  accounts: TradingAccount[];
  orders: TradingOrder[];
  positions: TradingPosition[];
}

/** Which of an account's reads a view needs: Live the snapshot and the orders, Orders the orders and the fills,
 * Positions the snapshot. The snapshot of Live, the view that reads both, is read with the trading day. */
export interface ReadParts {
  snapshot: boolean;
  orders: boolean;
  fills: boolean;
}

/** What one account's reads answered. */
export interface AccountAnswer {
  currency: string | null;
  equity: Decimal | null;
  day: AccountDay | null;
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
