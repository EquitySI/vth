import type { AlertsList, Severity } from "./alerts";
import type { Decimal, IsoTime } from "./common";
import type { LiveAccount, PaperSummary } from "./overview";

// The data of the Live summary (`/live`): the accounts, what they hold, the orders of the day, the alerts and the paper
// session, in five sources that load and fail on their own. They are the heads of the lists the other Live views show
// (`connectors accounts`, positions, orders, `alerts list`, `paper status`), so a figure here is the one a click on it finds.

/** One account as the table shows it. A figure the venue cannot be asked is null: the account has no session. */
export interface LiveAccountLine extends LiveAccount {
  currency: string | null;
  equity: Decimal | null;
  /** GAP: no command gives the profit of the day (the Accounts view has the same gap). */
  profit_today: Decimal | null;
  open_orders: number | null;
  positions: number | null;
}

export type OrderWord = "open" | "partial" | "filled" | "cancelled" | "rejected";

export interface LiveOrderLine {
  id: string;
  account: string;
  symbol: string;
  side: "BUY" | "SELL";
  qty: Decimal;
  price: Decimal | null;
  status: OrderWord;
  at: IsoTime;
  /** Why a rejected order was refused, in the PC's words. */
  reason: string | null;
}

/** The orders of the last 24 hours and the newest five. */
export interface LiveOrders {
  today: { filled: number; open: number; rejected: number };
  rows: LiveOrderLine[];
}

export interface LivePositionLine {
  account: string;
  symbol: string;
  qty: Decimal;
  currency: string;
  /** The market value of the position. */
  notional: Decimal;
  profit: Decimal;
}

/** Every open position counted, the five largest by notional listed. */
export interface LivePositions {
  open: number;
  /** The notional by currency: positions of two currencies are not added. */
  notional: { currency: string; value: Decimal }[];
  rows: LivePositionLine[];
}

/** `alerts list --limit 5` and the unread counts by severity. GAP: the list carries the unread count and the worst severity
 * only; the strip says how many of each, so the design reads `by_severity` with it. */
export interface LiveAlerts extends AlertsList {
  by_severity: Record<Severity, number>;
}

export type LiveHomeEvent =
  | { type: "account"; account: LiveAccount }
  | { type: "order"; orders: LiveOrders }
  | { type: "paper_tick"; paper: PaperSummary };

export interface LiveHomeApi {
  accounts(signal?: AbortSignal): Promise<LiveAccountLine[]>;
  positions(signal?: AbortSignal): Promise<LivePositions>;
  orders(signal?: AbortSignal): Promise<LiveOrders>;
  /** `alerts list --limit 5`: the newest five, read or not, with the counts. */
  alerts(signal?: AbortSignal): Promise<LiveAlerts>;
  paper(signal?: AbortSignal): Promise<PaperSummary>;
  /** `connectors halt KEY`: the answer is the account, halted. */
  halt(key: string, signal?: AbortSignal): Promise<LiveAccount>;
  subscribe(onEvent: (event: LiveHomeEvent) => void): () => void;
}
