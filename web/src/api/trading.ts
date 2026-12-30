/** The reads of the live trading views (Live, Orders, Positions, Logs; Spec 16 sections 18.40 to 18.43).
 *
 *  Every account is read on its own and never as one document, so a slow venue holds back only its own row. The
 *  reads are the commands `connectors accounts`, `account`, `orders`, `fills` and `cancel` of the PC's own server;
 *  an account in status `needs_auth` is never read. Money stays the string the command wrote, and the sums are
 *  exact: `BigInt` over the decimal strings, never a float. */
import { ApiError as DesignError } from "../design/contract/common";
import type { AccountHead, UnknownFigures } from "../design/contract/connectors";
import type {
  AccountAnswer,
  AccountLog,
  LastOrder,
  LogEntry,
  LogNames,
  LogRowKind,
  LogsApi,
  ReadParts,
  StrategyChange,
  TradingApi,
  TradingOrder,
  TradingPosition,
} from "../design/contract/trading";
import { botsList } from "./bots";
import { run } from "./cli";
import { remoteDevices } from "./devices";
import {
  type AccountStatus,
  type AccountView,
  type Fill,
  type OrderState,
  type Snapshot,
  type UnknownOrder,
  accountFills,
  accountOrders,
  accountSnapshot,
  accountStatus,
  accountWithDay,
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

/** What the service says of an order that has no result (Spec 33 section 5.7). */
const UNKNOWN_STATUS: Readonly<Record<string, string>> = {
  "result unknown": "RESULT_UNKNOWN",
  at_venue: "AT_VENUE",
  not_at_venue: "NOT_AT_VENUE",
  day_over: "DAY_OVER",
  by_person: "BY_PERSON",
};

/** An order of `unknown` that is not open. Its fills and a sent cancel say more than the list; a part of the fills says so
 * only for an order that is known to be at the venue. */
function unknownRow(account: string, entry: UnknownOrder, rows: readonly AuditRow[], fills: readonly Fill[]): TradingOrder {
  const [fill] = fills;
  const symbol = entry.symbol ?? fill?.symbol;
  const side = entry.side ?? fill?.side;
  const known = pastRow(account, rows, fills);
  const filled = sumDecimals(fills.map((item) => item.qty));
  const limit = entry.limit_price ?? null;
  const all = entry.qty != null && fills.length > 0 && atLeast(filled, entry.qty);
  const settled = all ? "FILLED" : known?.status === "FILLED" || known?.status === "CANCELED" ? known.status : null;
  const part = entry.state === "at_venue" && fills.length > 0 ? "PARTIALLY_FILLED" : null;
  return {
    account,
    open: false,
    client_order_id: entry.client_order_id,
    symbol: symbol ?? "",
    side: side ?? "BUY",
    type: entry.type ?? (limit === null ? "MARKET" : "LIMIT"),
    qty: entry.qty ?? filled,
    filled_qty: filled,
    limit_price: limit,
    status: settled ?? part ?? UNKNOWN_STATUS[entry.state] ?? "UNKNOWN",
    updated_at: newest([entry.at, ...(entry.settled_at ? [entry.settled_at] : []), ...rows.map((row) => row.at), ...fills.map((item) => item.at)]),
    price: limit ?? onlyPrice(fills),
    ...(symbol && side && entry.qty ? {} : { bare: true }),
  };
}

/** Every order of an account, each id once: the open ones first (as the venue gives them), then each order the audit sent
 * or the service has no result for (`unknown`) that is not open, newest first. */
export function ordersOf(account: string, open: readonly OrderState[], history: readonly unknown[], fills: readonly Fill[], unknown: readonly UnknownOrder[] = []): TradingOrder[] {
  const audit = history as readonly AuditRow[];
  const fillsOf = (id: string) => fills.filter((fill) => fill.client_order_id === id);
  const openIds = new Set(open.map((order) => order.client_order_id));
  const without = new Map(unknown.map((entry) => [entry.client_order_id, entry]));
  const past = [...new Set([...audit.filter(isSentSubmit).map((row) => row.client_order_id), ...without.keys()])]
    .filter((id) => !openIds.has(id))
    .flatMap((id) => {
      const rows = audit.filter((entry) => entry.client_order_id === id);
      const entry = without.get(id);
      const row = entry ? unknownRow(account, entry, rows, fillsOf(id)) : pastRow(account, rows, fillsOf(id));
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
  /** The orders without a result; an older vth lists none. */
  unknown: UnknownOrder[];
  fills: Fill[] | null;
}

const NOT_READ = (key: string, status: AccountStatus): AccountReads => ({ key, status, snapshot: null, open_orders: null, history: null, unknown: [], fills: null });

async function statusOf(key: string): Promise<AccountStatus> {
  const account = (await viewed(listAccounts, "connectors accounts")).find((row) => row.key === key);
  if (!account) {
    throw new DesignError({ code: "CONNECTOR_ACCOUNT_NOT_FOUND", message: `no account '${key}'`, problems: [], retryable: false, command: "connectors accounts" });
  }
  return accountStatus(account);
}

/** The venue reads of one account, each part only when asked for. An account in status `needs_auth` or `unavailable` is
 * never read: no command goes out for it. The status is the caller's, or read from the PC's own `connectors accounts`. */
export async function accountReads(key: string, parts: ReadParts = ALL_PARTS, status?: AccountStatus): Promise<AccountReads> {
  const known = status ?? (await statusOf(key));
  if (known === "needs_auth" || known === "unavailable") {
    return NOT_READ(key, known);
  }
  const [snapshot, orders, fills] = await Promise.all([
    // Live alone reads the snapshot and the orders, and it alone shows the day: the day costs more reads of the venue.
    parts.snapshot ? viewed(() => (parts.orders ? accountWithDay(key) : accountSnapshot(key)), "connectors account") : null,
    parts.orders ? viewed(() => accountOrders(key), "connectors orders") : null,
    parts.fills ? viewed(() => accountFills(key), "connectors fills") : null,
  ]);
  return {
    key,
    status: known,
    snapshot,
    open_orders: orders?.open_orders ?? null,
    history: orders?.history ?? null,
    unknown: orders?.unknown ?? [],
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
  notional: position.notional,
  unrealized_pnl: position.unrealized_pnl,
  mark_at: position.mark_at,
  average_source: position.average_source,
  unknown: position.unknown,
});

/** What one account's reads mean for the three views. A part that was not read leaves its figures null. */
export function answerOf(key: string, reads: AccountReads): AccountAnswer {
  const orders = reads.open_orders && reads.history ? ordersOf(key, reads.open_orders, reads.history, reads.fills ?? [], reads.unknown) : null;
  return {
    currency: reads.snapshot?.currency ?? null,
    equity: reads.snapshot?.equity ?? null,
    day: reads.snapshot?.day ?? null,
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
    unavailable: view.unavailable ?? null,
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

// -- positions by symbol (`connectors positions --by symbol`) -----------------------------------------------------------

/** One symbol held in one currency: the quantity summed over the accounts that hold it. Two currencies are never added:
 * a symbol held in two is two rows. A figure a venue did not give makes the sum null, never a partial sum. */
export interface SymbolPosition {
  symbol: string;
  currency: string | null;
  qty: string;
  avg_price: string | null;
  market_value: string | null;
  // The mark and the profit over the accounts (Spec 33 section 10.3); an older vth leaves them out.
  market_price?: string | null | undefined;
  mark_at?: string | null | undefined;
  unrealized_pnl?: string | null | undefined;
  unknown?: UnknownFigures | undefined;
  accounts: string[];
}

/** An account the venue could not answer for: its positions are not in the sums. */
export interface UnreadAccount {
  key: string;
  code: string;
  message: string;
}

export interface PositionsBySymbol {
  positions: SymbolPosition[];
  errors: UnreadAccount[];
}

/** `connectors positions --by symbol`: every account's snapshot read by the server, summed by symbol and currency. */
export const positionsBySymbol = (): Promise<PositionsBySymbol> =>
  viewed(async () => {
    const data = await run<{ positions: SymbolPosition[]; errors?: UnreadAccount[] }>(["connectors", "positions", "--by", "symbol"]);
    return { positions: data.positions, errors: data.errors ?? [] };
  }, "connectors positions");

// -- the account log (Logs, Spec 16 section 18.43) ----------------------------------------------------------------------

/** Show 100 more raises the limit by this much, up to `LOG_MAX`; the first read takes this many. */
export const LOG_PAGE = 100;
/** The most `connectors log` gives for an account (Spec 33 section 14.6). */
export const LOG_MAX = 500;
/** The version switches read for each account. */
export const HISTORY_LIMIT = 100;

/** `connectors log KEY --limit N`: the account's orders and events, newest first, read from two files of the PC. */
export const logArgv = (key: string, limit: number): (string | number)[] => ["connectors", "log", key, "--limit", limit];

/** `strategies history KEY --limit 100`: the account's version switches, newest first. */
export const historyArgv = (key: string): (string | number)[] => ["strategies", "history", key, "--limit", String(HISTORY_LIMIT)];

/** An item of `vt.connectors.log.v1`: a field the item lacks is null. */
export interface LogItem {
  at: string;
  kind: Exclude<LogRowKind, "switch">;
  actor: string | null;
  client_order_id: string | null;
  symbol: string | null;
  side: "BUY" | "SELL" | null;
  order_value: string | null;
  currency: string | null;
  price_source: "limit" | "bid" | "ask" | "reference_price" | null;
  error: string | null;
  reason: string | null;
}

/** An item of `vt.strategies.history.v1`. */
export interface AssignmentItem {
  action: StrategyChange["action"];
  strategy: string | null;
  version: number | null;
  effective_from: string;
  by: string;
  at: string;
}

/** The instant of a row; a time that does not read puts its row last. */
const instant = (at: string): number => {
  const value = Date.parse(at);
  return Number.isNaN(value) ? Number.NEGATIVE_INFINITY : value;
};

/** One account's rows: the items of `connectors log` and the switches of `strategies history`, newest first by `at`.
 * Rows of one instant keep the order the files gave (an event before an order, a log row before a switch). The id of
 * a row is its account, its time, its kind and its client order id, and a number when two rows are alike. */
export function entriesOf(account: string, items: readonly LogItem[], history: readonly AssignmentItem[]): LogEntry[] {
  const rows: LogEntry[] = [
    ...items.map((item) => ({
      at: item.at,
      account,
      kind: item.kind,
      actor: item.actor ?? null,
      client_order_id: item.client_order_id ?? null,
      symbol: item.symbol ?? null,
      side: item.side ?? null,
      order_value: item.order_value ?? null,
      currency: item.currency ?? null,
      price_source: item.price_source ?? null,
      error: item.error ?? null,
      reason: item.reason ?? null,
      id: "",
      change: null,
    })),
    ...history.map(
      (row): LogEntry => ({
        at: row.at,
        account,
        kind: "switch",
        actor: row.by ?? null,
        client_order_id: null,
        symbol: null,
        side: null,
        order_value: null,
        currency: null,
        price_source: null,
        error: null,
        reason: null,
        id: "",
        change: { action: row.action, strategy: row.strategy ?? null, version: row.version ?? null, effective_from: row.effective_from },
      }),
    ),
  ];
  rows.sort((a, b) => instant(b.at) - instant(a.at));
  const seen = new Map<string, number>();
  return rows.map((row) => {
    const base = `${account}|${row.at}|${row.kind}|${row.client_order_id ?? ""}`;
    const n = seen.get(base) ?? 0;
    seen.set(base, n + 1);
    return { ...row, id: n === 0 ? base : `${base}|${n}` };
  });
}

/** The rows of several accounts as one list, newest first; rows of one instant keep their account's order. */
export function mergeEntries(logs: readonly (readonly LogEntry[])[]): LogEntry[] {
  return logs.flat().sort((a, b) => instant(b.at) - instant(a.at));
}

/** The trail of one account: its two reads, side by side. Both are the PC's own files and nothing reaches a venue, so an
 * account that needs a sign-in is read as well. */
export async function accountLog(head: AccountHead, limit: number): Promise<AccountLog> {
  const [log, history] = await Promise.all([
    viewed(() => run<{ key: string; items: LogItem[]; total: number }>(logArgv(head.key, limit)), "connectors log"),
    viewed(() => run<{ account: string; items: AssignmentItem[] }>(historyArgv(head.key)), "strategies history"),
  ]);
  return { entries: entriesOf(head.key, log.items, history.items), total: log.total, read: log.items.length };
}

/** The names of the bots and of the paired devices: a read that fails gives none, and a row then shows the id. */
async function readNames(): Promise<LogNames> {
  const [bots, devices] = await Promise.allSettled([botsList(), remoteDevices()]);
  return {
    bots: bots.status === "fulfilled" ? Object.fromEntries(bots.value.items.map((bot) => [bot.id, bot.name])) : {},
    devices: devices.status === "fulfilled" ? Object.fromEntries(devices.value.map((device) => [device.id, device.name])) : {},
  };
}

/** The Logs view's calls (`LogsApi` of the contract). They read only, and call only the PC's own server. */
export const logsApi: LogsApi = {
  async accounts() {
    return (await viewed(listAccounts, "connectors accounts")).map(headOf);
  },
  log: accountLog,
  names: readNames,
};
