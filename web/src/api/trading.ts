/** The reads of the live trading views (Live, Orders, Positions; Spec 16 sections 18.40 to 18.42).
 *
 *  Every account is read on its own and never as one document, so a slow venue holds back only its own row. The
 *  reads are the commands `connectors accounts`, `account`, `orders`, `fills` and `cancel` of the PC's own server;
 *  an account in status `needs_auth` is never read. Money stays the string the command wrote, and the sums are
 *  exact: `BigInt` over the decimal strings, never a float. */
import { ApiError as DesignError } from "../design/contract/common";
import type { AccountHead } from "../design/contract/connectors";
import type { AccountAnswer, LastOrder, ReadParts, TradingApi, TradingOrder, TradingPosition } from "../design/contract/trading";
import {
  type AccountStatus,
  type AccountView,
  type Fill,
  type OrderState,
  type Snapshot,
  accountFills,
  accountOrders,
  accountSnapshot,
  accountStatus,
  listAccounts,
  ordersApi,
} from "./connectors";
import { viewed } from "./settings";

// -- exact sums -----------------------------------------------------------------------------------------------------

const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/;

interface Parsed {
  /** The value times 10 to the power of `scale`. */
  units: bigint;
  scale: number;
}

function parseDecimal(text: string): Parsed {
  const match = DECIMAL.exec(text);
  if (!match) {
    throw new RangeError(`'${text}' is not a decimal`);
  }
  const [, sign, whole, fraction = ""] = match;
  const units = BigInt(`${whole}${fraction}`);
  return { units: sign === "-" ? -units : units, scale: fraction.length };
}

function formatUnits(units: bigint, scale: number): string {
  const negative = units < 0n;
  const digits = (negative ? -units : units).toString().padStart(scale + 1, "0");
  const text = scale === 0 ? digits : `${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
  return negative ? `-${text}` : text;
}

/** The sum of decimal strings, exact, with the largest scale of its inputs: `["0.1", "0.2"]` is `"0.3"`. A value that
 * is not a plain decimal throws: money is never guessed. */
export function sumDecimals(values: readonly string[]): string {
  const parsed = values.map(parseDecimal);
  const scale = Math.max(0, ...parsed.map((value) => value.scale));
  const total = parsed.reduce((sum, value) => sum + value.units * 10n ** BigInt(scale - value.scale), 0n);
  return formatUnits(total, scale);
}

/** Whether `a` is at least `b`, exactly. */
function atLeast(a: string, b: string): boolean {
  const left = parseDecimal(a);
  const right = parseDecimal(b);
  const scale = Math.max(left.scale, right.scale);
  return left.units * 10n ** BigInt(scale - left.scale) >= right.units * 10n ** BigInt(scale - right.scale);
}

/** One sum for each currency, in the order the currencies first appear. A row without a value or a currency adds
 * nothing, and two currencies are never added. */
export function sumByCurrency<T>(
  rows: readonly T[],
  value: (row: T) => string | null,
  currency: (row: T) => string | null,
): { currency: string; total: string }[] {
  const groups = new Map<string, string[]>();
  for (const row of rows) {
    const amount = value(row);
    const unit = currency(row);
    if (amount !== null && unit !== null) {
      groups.set(unit, [...(groups.get(unit) ?? []), amount]);
    }
  }
  return [...groups].map(([unit, amounts]) => ({ currency: unit, total: sumDecimals(amounts) }));
}

// -- what an account's order audit and fills say ----------------------------------------------------------------------

/** A row of `history` in `connectors orders`: the order audit (Spec 33 D8), oldest first. */
export interface AuditRow {
  at: string;
  action: string;
  client_order_id: string;
  dry_run: boolean;
  sent: boolean;
  request?: {
    client_order_id?: string;
    symbol?: string;
    side?: "BUY" | "SELL";
    type?: "MARKET" | "LIMIT";
    qty?: string;
    limit_price?: string | null;
  } | null;
  result?: { status?: string; canceled?: boolean; [field: string]: unknown } | null;
  error?: { code: string; message: string } | null;
}

const isSentSubmit = (row: AuditRow): boolean => row.action === "submit" && row.sent && !row.dry_run;
const time = (at: string): number => Date.parse(at);
const newest = (times: readonly string[]): string => times.reduce((best, at) => (time(at) > time(best) ? at : best));

/** The newest order the audit sent, as Live shows it ("Buy BTCUSDT, 12 min ago"). */
export function lastOrderOf(history: readonly AuditRow[]): LastOrder | null {
  let last: AuditRow | null = null;
  for (const row of history) {
    if (isSentSubmit(row) && row.request?.symbol && row.request.side && (last === null || time(row.at) >= time(last.at))) {
      last = row;
    }
  }
  return last && last.request?.symbol && last.request.side ? { at: last.at, side: last.request.side, symbol: last.request.symbol } : null;
}

const onlyPrice = (fills: readonly Fill[]): string | null => (fills.length === 1 ? (fills[0]?.price ?? null) : null);

function openRow(account: string, order: OrderState, fills: readonly Fill[]): TradingOrder {
  return {
    account,
    open: true,
    client_order_id: order.client_order_id,
    symbol: order.symbol,
    side: order.side,
    type: order.type,
    qty: order.qty,
    filled_qty: order.filled_qty,
    limit_price: order.limit_price ?? null,
    status: order.status,
    updated_at: order.updated_at,
    price: order.avg_fill_price ?? order.limit_price ?? onlyPrice(fills),
  };
}

/** A past order's state: `FILLED` when its fills add up to its quantity, `CANCELED` when a sent cancel row names it,
 * else its audit result's status. A sent order that has no answer is `UNKNOWN`, and `UNKNOWN` is never guessed away
 * (Spec 33 D9). */
function pastRow(account: string, rows: readonly AuditRow[], fills: readonly Fill[]): TradingOrder | null {
  const submits = rows.filter(isSentSubmit);
  const first = submits.find((row) => row.request?.symbol && row.request.side && row.request.qty);
  const request = first?.request;
  if (!first || !request?.symbol || !request.side || !request.qty) {
    return null;
  }
  const filled = sumDecimals(fills.map((fill) => fill.qty));
  const cancelled = rows.some((row) => row.action === "cancel" && row.sent && !row.error && row.result?.canceled !== false);
  const answered = submits.filter((row) => row.result?.status).at(-1)?.result?.status;
  const status = fills.length > 0 && atLeast(filled, request.qty) ? "FILLED" : cancelled ? "CANCELED" : (answered ?? "UNKNOWN");
  const limit = request.limit_price ?? null;
  return {
    account,
    open: false,
    client_order_id: first.client_order_id,
    symbol: request.symbol,
    side: request.side,
    type: request.type ?? (limit === null ? "MARKET" : "LIMIT"),
    qty: request.qty,
    filled_qty: filled,
    limit_price: limit,
    status,
    updated_at: newest([...rows.map((row) => row.at), ...fills.map((fill) => fill.at)]),
    price: limit ?? onlyPrice(fills),
  };
}

/** Every order of an account: the open ones first (as the venue gives them), then each order the audit sent that is
 * not open, newest first. */
export function ordersOf(account: string, open: readonly OrderState[], history: readonly unknown[], fills: readonly Fill[]): TradingOrder[] {
  const audit = history as readonly AuditRow[];
  const fillsOf = (id: string) => fills.filter((fill) => fill.client_order_id === id);
  const openIds = new Set(open.map((order) => order.client_order_id));
  const past = [...new Set(audit.filter(isSentSubmit).map((row) => row.client_order_id))]
    .filter((id) => !openIds.has(id))
    .flatMap((id) => {
      const row = pastRow(account, audit.filter((entry) => entry.client_order_id === id), fillsOf(id));
      return row ? [row] : [];
    })
    .sort((a, b) => time(b.updated_at) - time(a.updated_at));
  return [...open.map((order) => openRow(account, order, fillsOf(order.client_order_id))), ...past];
}

// -- the reads of one account -----------------------------------------------------------------------------------------

/** Every part is asked for, as Spec 16 sections 18.40 to 18.42 list them. */
export const ALL_PARTS: ReadParts = { snapshot: true, orders: true, fills: true };

export interface AccountReads {
  key: string;
  status: AccountStatus;
  snapshot: Snapshot | null;
  open_orders: OrderState[] | null;
  history: unknown[] | null;
  fills: Fill[] | null;
}

const NOT_READ = (key: string, status: AccountStatus): AccountReads => ({ key, status, snapshot: null, open_orders: null, history: null, fills: null });

async function statusOf(key: string): Promise<AccountStatus> {
  const account = (await viewed(listAccounts, "connectors accounts")).find((row) => row.key === key);
  if (!account) {
    throw new DesignError({ code: "CONNECTOR_ACCOUNT_NOT_FOUND", message: `no account '${key}'`, problems: [], retryable: false, command: "connectors accounts" });
  }
  return accountStatus(account);
}

/** The venue reads of one account, each part only when asked for. An account in status `needs_auth` is never read: no
 * command goes out for it. The status is the caller's, or read from the PC's own `connectors accounts`. */
export async function accountReads(key: string, parts: ReadParts = ALL_PARTS, status?: AccountStatus): Promise<AccountReads> {
  const known = status ?? (await statusOf(key));
  if (known === "needs_auth") {
    return NOT_READ(key, known);
  }
  const [snapshot, orders, fills] = await Promise.all([
    parts.snapshot ? viewed(() => accountSnapshot(key), "connectors account") : null,
    parts.orders ? viewed(() => accountOrders(key), "connectors orders") : null,
    parts.fills ? viewed(() => accountFills(key), "connectors fills") : null,
  ]);
  return {
    key,
    status: known,
    snapshot,
    open_orders: orders?.open_orders ?? null,
    history: orders?.history ?? null,
    fills: fills?.fills ?? null,
  };
}

const positionOf = (account: string, position: Snapshot["positions"][number]): TradingPosition => ({
  account,
  symbol: position.symbol,
  qty: position.qty,
  avg_price: position.avg_price,
  market_price: position.market_price,
  market_value: position.market_value,
});

/** What one account's reads mean for the three views. A part that was not read leaves its figures null. */
export function answerOf(key: string, reads: AccountReads): AccountAnswer {
  const orders = reads.open_orders && reads.history ? ordersOf(key, reads.open_orders, reads.history, reads.fills ?? []) : null;
  return {
    currency: reads.snapshot?.currency ?? null,
    equity: reads.snapshot?.equity ?? null,
    positions: reads.snapshot ? reads.snapshot.positions.map((position) => positionOf(key, position)) : null,
    orders,
    last_order: reads.history ? lastOrderOf(reads.history as AuditRow[]) : null,
  };
}

// -- a halt answered on this page ------------------------------------------------------------------------------------

const halted = new Set<(head: AccountHead) => void>();

/** The top bar, the palette or Home halted an account: the views that show it learn the answer without another read. */
export function announceHalted(head: AccountHead): void {
  for (const listener of [...halted]) {
    listener(head);
  }
}

/** Listens for `announceHalted`; returns the stop. */
export function onHaltedAnswer(listener: (head: AccountHead) => void): () => void {
  halted.add(listener);
  return () => halted.delete(listener);
}

// -- the calls of the views ---------------------------------------------------------------------------------------------

function headOf(view: AccountView): AccountHead {
  const status = accountStatus(view);
  return {
    key: view.key,
    connector: view.connector,
    account: view.account,
    environment: view.environment,
    status,
    live_enabled: view.live_enabled,
    halted: view.halted,
    caps_currency: view.caps_currency ?? null,
    max_order_value: view.max_order_value ?? null,
    max_orders_per_day: view.max_orders_per_day ?? null,
    max_notional_per_day: view.max_notional_per_day ?? null,
    session: { present: view.session.present, expires_at: view.session.expires_at ?? null },
    authenticated_at: view.authenticated_at ?? null,
    updated_at: view.updated_at,
    strategy: view.strategy ?? null,
    can_halt: !view.halted,
    connector_name: view.connector,
  };
}

/** The live trading views' calls (`TradingApi` of the contract). They call only the PC's own server. */
export const tradingApi: TradingApi = {
  async accounts() {
    return (await viewed(listAccounts, "connectors accounts")).map(headOf);
  },
  async read(head, parts) {
    return answerOf(head.key, await accountReads(head.key, parts, head.status));
  },
  async cancel(key, clientOrderId) {
    await ordersApi.cancel(key, clientOrderId);
  },
  onHalted: onHaltedAnswer,
};
