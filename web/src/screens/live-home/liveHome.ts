import type { Alert, AlertsList, Severity } from "../../design/contract/alerts";
import type { Decimal, ErrorView, ScreenState } from "../../design/contract/common";
import type { TradingAccount, TradingOrder, TradingPosition, TradingRows } from "../../design/contract/trading";
import { ATTENTION_LIMIT, criticalAlerts, criticalItem, haltedItem, signInItem, type AttentionItem } from "../overview/attention";
import { formatAgo, formatCount } from "../shared/format";
import { moreThan } from "../trading-shared/changes";
import { NOT_ALL_READ, amount, answered, sumReason, sumsText, wholeSums } from "../trading-shared/words";

// The Live summary's figures and rules, as pure functions of what the page read: the accounts, positions and orders of
// the per-account reads of the trading views, and `alerts list`. The profits are the PC's own figures (Spec 33 section
// 10.3); the one sum made here is the notional over the accounts, exact and for each currency.

/** The alerts the summary reads, newest first, read or not: the card shows five, the strip counts the unread by severity. */
export const ALERTS_READ = 50;
/** The rows each card lists; Open has the rest. */
export const CARD_ROWS = 5;

const DAY_MS = 24 * 60 * 60 * 1000;

// --- the accounts -----------------------------------------------------------------------------------------------------

export function accountCounts(accounts: readonly TradingAccount[]) {
  return {
    total: accounts.length,
    liveMoney: accounts.filter((account) => account.environment === "LIVE").length,
    sandbox: accounts.filter((account) => account.environment === "SANDBOX").length,
    halted: accounts.filter((account) => account.status === "halted").length,
  };
}

/** "1 live money, 2 sandbox, 1 halted": a part left out when it is 0. */
export function accountsNote(accounts: readonly TradingAccount[]): string {
  const counts = accountCounts(accounts);
  return [
    counts.liveMoney > 0 ? `${formatCount(counts.liveMoney)} live money` : "",
    counts.sandbox > 0 ? `${formatCount(counts.sandbox)} sandbox` : "",
    counts.halted > 0 ? `${formatCount(counts.halted)} halted` : "",
  ]
    .filter(Boolean)
    .join(", ");
}

// --- the positions ----------------------------------------------------------------------------------------------------

/** The size of a value; one the venue did not give goes last. */
const magnitude = (value: Decimal | null): Decimal => (value === null ? "-1" : value.startsWith("-") ? value.slice(1) : value);

/** The positions largest first by notional (the venue's `market_value`, short or long alike), compared exactly. */
export function largestPositions(positions: readonly TradingPosition[], limit = CARD_ROWS): TradingPosition[] {
  return [...positions]
    .sort((a, b) => {
      const x = magnitude(a.market_value);
      const y = magnitude(b.market_value);
      return moreThan(x, y) ? -1 : moreThan(y, x) ? 1 : a.symbol.localeCompare(b.symbol) || a.account.localeCompare(b.account);
    })
    .slice(0, limit);
}

/** "Notional total: 19,500 USDT", one figure for each currency. It needs every account: with one that was not read there is
 * no number, and a dash has its reason beside it, since the figure of the strip is itself a button. */
export function notionalNote(rows: TradingRows): string {
  const state = answered(rows.accounts);
  if (state !== "all") {
    return `Notional total: ${state === "reading" ? "Reading..." : NOT_ALL_READ}`;
  }
  const currencies = new Map(rows.accounts.map((account) => [account.key, account.currency]));
  const totals = wholeSums(rows.positions, (p) => ({ value: p.notional, why: p.unknown?.notional }), (p) => currencies.get(p.account) ?? null);
  const why = sumReason(totals);
  return `Notional total: ${totals.length === 0 ? "0" : sumsText(totals, amount)}${why ? ` (${why})` : ""}`;
}

// --- the orders -------------------------------------------------------------------------------------------------------

export interface OrdersToday {
  filled: number;
  open: number;
  rejected: number;
}

const within = (order: TradingOrder, now: Date): boolean => now.getTime() - Date.parse(order.updated_at) <= DAY_MS;

/** The orders of the last 24 hours: filled, still on the book, refused by the venue. An open order counts whenever it was sent. */
export function ordersToday(orders: readonly TradingOrder[], now: Date): OrdersToday {
  const today = orders.filter((order) => order.open || within(order, now));
  return {
    filled: today.filter((order) => !order.open && order.status === "FILLED").length,
    open: today.filter((order) => order.open).length,
    rejected: today.filter((order) => order.status === "REJECTED").length,
  };
}

export const ordersTotal = (today: OrdersToday): number => today.filled + today.open + today.rejected;

/** The newest orders first, by the time they last changed. */
export function latestOrders(orders: readonly TradingOrder[], limit = CARD_ROWS): TradingOrder[] {
  return [...orders].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at)).slice(0, limit);
}

export const rejectedToday = (orders: readonly TradingOrder[], now: Date): TradingOrder[] =>
  orders.filter((order) => order.status === "REJECTED" && within(order, now));

// --- the alerts -------------------------------------------------------------------------------------------------------

export interface LiveAlerts {
  list: AlertsList;
  /** The unread alerts among those read, by severity: the PC's list gives the unread count and the worst severity only. */
  by_severity: Record<Severity, number>;
  /** How many unread alerts the counts cover: fewer than `list.unread` when more are unread than were read. */
  counted: number;
}

export function liveAlertsOf(list: AlertsList): LiveAlerts {
  const unread = list.items.filter((alert) => !alert.read);
  const of = (severity: Severity) => unread.filter((alert) => alert.severity === severity).length;
  return { list, by_severity: { critical: of("critical"), warning: of("warning"), info: of("info") }, counted: unread.length };
}

const SEVERITIES: readonly Severity[] = ["critical", "warning", "info"];

/** "1 critical, 2 warning": the unread alerts by severity, a part left out when it is 0. */
export function severityNote(alerts: LiveAlerts): string | undefined {
  if (alerts.list.unread === 0) {
    return undefined;
  }
  const parts = SEVERITIES.filter((severity) => alerts.by_severity[severity] > 0)
    .map((severity) => `${formatCount(alerts.by_severity[severity])} ${severity}`)
    .join(", ");
  return alerts.counted < alerts.list.unread ? `${formatCount(alerts.counted)} of them read: ${parts}` : parts;
}

export const newestAlerts = (alerts: LiveAlerts, limit = CARD_ROWS): Alert[] => alerts.list.items.slice(0, limit);

// --- needs attention --------------------------------------------------------------------------------------------------

export function rejectedItem(order: TradingOrder, now: Date): AttentionItem {
  return {
    id: `order:${order.account}/${order.client_order_id}`,
    word: "Rejected",
    icon: "alert",
    tone: "warning",
    // Data only, so it reads the same in every language.
    title: `${order.symbol} · ${order.account}`,
    detail: `The order was refused. ${formatAgo(order.updated_at, now)}`,
    action: { label: "Open", address: "/trading/orders" },
  };
}

/** What needs a person first: a halted account, an unread critical alert (not one about a halted account listed), an
 * order refused in the last day, an account that needs to sign in. */
export function liveAttention(rows: TradingRows | null, alerts: LiveAlerts | null, now: Date): AttentionItem[] {
  const accounts = rows?.accounts ?? [];
  const halted = accounts.filter((account) => account.status === "halted");
  return [
    ...halted.map(haltedItem),
    ...criticalAlerts(alerts?.list.items ?? [], new Set(halted.map((account) => account.key))).map(criticalItem),
    ...rejectedToday(rows?.orders ?? [], now).map((order) => rejectedItem(order, now)),
    ...accounts.filter((account) => account.status === "needs_auth").map(signInItem),
  ].slice(0, ATTENTION_LIMIT);
}

// --- the cards' own states --------------------------------------------------------------------------------------------

/** The accounts a card asks a venue about: one that needs a sign-in, or whose connector is gone, is never read. */
const asked = (rows: TradingRows): TradingAccount[] => rows.accounts.filter((account) => account.read !== "not_read");

/** Why a card made from the accounts' own reads has nothing to show: every account asked failed. */
function failureOf(rows: TradingRows): ErrorView | null {
  const accounts = asked(rows);
  return accounts.length > 0 && accounts.every((account) => account.read === "failed") ? (accounts[0]?.error ?? null) : null;
}

/** A card made from the book, in its own state: its data; empty when the accounts that answered have no rows; still loading
 * while an account with no answer yet may have some; and failed on its own, with its own Try again, when no account
 * answered. An account that failed among others says so on its row of the Accounts card, with its Retry. */
export function cardOf<T>(book: ScreenState<TradingRows>, read: (rows: TradingRows) => T, isEmpty: (data: T) => boolean): ScreenState<T> {
  if (book.data === null) {
    return { ...book, data: null };
  }
  const failure = failureOf(book.data);
  if (failure) {
    return { ...book, status: "error", data: null, error: failure, stale: false };
  }
  const data = read(book.data);
  if (!isEmpty(data)) {
    return { ...book, data, status: "full", error: null, stale: false };
  }
  const waiting = asked(book.data).some((account) => account.read === "reading" && account.positions === null && account.open_orders === null);
  return waiting ? { ...book, data: null, status: "loading", error: null, stale: false } : { ...book, data, status: "empty", error: null, stale: false };
}

export type LiveMode = "loading" | "error" | "empty" | "cards";

/** What the whole page shows: the accounts are its spine, so no account at all is the page that offers the first connection. */
export function liveMode(book: ScreenState<TradingRows>): LiveMode {
  if (book.data === null) {
    return book.status === "error" ? "error" : "loading";
  }
  return book.data.accounts.length === 0 ? "empty" : "cards";
}

/** A short fingerprint of what a card shows, so a re-read that changed it marks it Updated. */
export function fingerprint(value: unknown): string {
  return JSON.stringify(value);
}
