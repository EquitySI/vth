/**
 * The reads of Live and of an account's page (Spec 16 sections 18.19 and 18.40, Spec 30 section 13.2), and the halt, each
 * one a call to the paired PC through the builders of `argv.ts`:
 *
 * - Live: `connectors accounts`, then for each account that is signed in (not `needs_auth`), on its own, `connectors account`
 *   and `connectors orders`.
 * - An account: `connectors account`, `connectors orders --open`, `connectors fills --since`, `connectors doctor` and
 *   `live drift`.
 * - The one write on the connectors, `connectors halt`. No resume, enable, disable, add, submit, cancel or version
 *   switch has a call here.
 *
 * The answers take the shapes of the design's contract; a failure rejects with an `ApiError` that holds the CLI's
 * message and problems verbatim, which the screen shows. Money stays the string the CLI wrote.
 */
import { ApiError } from "../design/contract/common";
import type {
  AccountFill,
  AccountHead,
  AccountRow,
  AccountSnapshot,
  DoctorCheck,
  DriftReport,
  OpenOrder,
} from "../design/contract/connectors";
import type { AccountStrategy } from "../design/contract/strategies";
import type { LiveAccount } from "../design/contract/overview";
import type { LastOrder } from "../design/contract/trading";
import { argv } from "./argv";
import { CommandError, errorViewOf, unwrap } from "./errors";
import { requestId } from "./requestId";
import type { Envelope, Transport } from "./transport";
import type {
  ConnectorAccount,
  ConnectorFill,
  ConnectorFillsPage,
  ConnectorOrders,
  ConnectorSnapshot,
} from "./types";

/** What `connectors halt` answers (`vt.connectors.change.v1`): the account after the change. */
interface HaltChange {
  action: string;
  key: string;
  account: { halted: boolean; updated_at?: string } | null;
  reason: string | null;
}

/** The page a fills read walks: `connectors fills` lists oldest first, and a page with no fills is the head. */
export const FILLS_PAGE_CAP = 10;

/** The newest fills the detail shows at first, and how many "Show more" adds (Spec 16 section 18.19). */
export const FILLS_ROWS = 25;

/** What one account's two reads give the Live card. A null figure is one the PC could not give. */
export interface LiveFigures {
  currency: string | null;
  equity: string | null;
  open_orders: number | null;
  positions: number | null;
  last_order: LastOrder | null;
}

export interface LiveApi {
  /** `connectors accounts`: every account, from the PC's own files (no venue call). */
  accounts(signal?: AbortSignal): Promise<AccountHead[]>;
  /** The same accounts as the Feed counts them: the key, the kind of money and what each does. */
  states(signal?: AbortSignal): Promise<LiveAccount[]>;
  /** `connectors account` and `connectors orders` of one account; never asked for an account in `needs_auth`. */
  figures(head: Pick<AccountHead, "key" | "status"> & Partial<Pick<AccountHead, "session" | "authenticated_at">>, signal?: AbortSignal): Promise<LiveFigures>;
  /** One account, from `connectors accounts`. */
  head(key: string, signal?: AbortSignal): Promise<AccountHead>;
  snapshot(key: string, signal?: AbortSignal): Promise<AccountSnapshot>;
  openOrders(key: string, signal?: AbortSignal): Promise<OpenOrder[]>;
  /** The newest `limit` fills, newest first. */
  fills(key: string, limit: number, signal?: AbortSignal): Promise<AccountFill[]>;
  doctor(key: string, signal?: AbortSignal): Promise<DoctorCheck[]>;
  /** Null: no drift report yet for this account. */
  drift(key: string, signal?: AbortSignal): Promise<DriftReport | null>;
  /** `connectors halt KEY`, once. It resolves only when the PC says the account is halted. */
  halt(key: string, signal?: AbortSignal): Promise<{ key: string; updated_at: string | null }>;
}

async function read<T>(transport: Transport, args: string[], signal: AbortSignal | undefined, tap?: string): Promise<T> {
  try {
    const options = { ...(signal ? { signal } : {}), ...(tap === undefined ? {} : { requestId: tap }) };
    const envelope = await transport.run(args, signal || tap ? options : undefined);
    return unwrap<T>(envelope as Envelope<T>);
  } catch (error) {
    throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, args));
  }
}

// --------------------------------------------------------------------------------------------------- accounts

/** An account as the Feed counts it: halted first, then one that needs the person to sign in on the PC (no session, or a
 * step pending), then one that trades (live orders enabled) and one that is ready. */
export function liveAccountOf(account: ConnectorAccount): LiveAccount {
  const signedIn = Boolean(account.session?.present || account.authenticated_at) && !account.pending;
  const status: LiveAccount["status"] = account.halted ? "halted" : !signedIn ? "needs_auth" : account.live_enabled ? "live" : "ready";
  return { key: account.key, environment: account.environment, status };
}

/** `connectors accounts` gives `strategy` as `NAME@V` text (Spec 40 section 11.1); an object with the same names is read too. */
type WireVersion = string | { name: string | null; version: number | null; since?: string; due?: boolean; effective_from?: string } | null | undefined;

interface WireAccount extends ConnectorAccount {
  caps_currency?: string | null;
  strategy?: { active?: WireVersion; pending?: WireVersion } | null;
}

/** "crypto_core@2" as a name and a version, or null for what is not one. */
export function parseVersion(text: string): { name: string; version: number } | null {
  const at = text.lastIndexOf("@");
  const version = Number(text.slice(at + 1));
  if (at <= 0 || !Number.isInteger(version) || version < 1) {
    return null;
  }
  return { name: text.slice(0, at), version };
}

function versionOf(value: WireVersion): { name: string; version: number; since: string; due: boolean; effective_from: string } | null {
  if (value === null || value === undefined) {
    return null;
  }
  const named = typeof value === "string" ? parseVersion(value) : value.name !== null && value.version !== null ? { name: value.name, version: value.version } : null;
  if (named === null) {
    return null;
  }
  const detail: { since?: string; due?: boolean; effective_from?: string } = typeof value === "string" ? {} : value;
  return { ...named, since: detail.since ?? "", due: detail.due ?? false, effective_from: detail.effective_from ?? "" };
}

/** The version line of an account: what it runs and what waits for its bar. Null: it never ran a version. */
export function strategyOf(wire: WireAccount["strategy"]): AccountStrategy | null {
  const active = versionOf(wire?.active);
  const pending = versionOf(wire?.pending);
  if (active === null && pending === null) {
    return null;
  }
  return {
    active: active && { name: active.name, version: active.version, since: active.since, due: active.due },
    pending: pending && { name: pending.name, version: pending.version, effective_from: pending.effective_from },
  };
}

/** The account as the screens hold it: its one status (halted, then a missing session, then live, else ready), as Home counts it. */
export function headOf(account: WireAccount): AccountHead {
  const row: AccountRow = {
    key: account.key,
    connector: account.connector,
    account: account.account,
    environment: account.environment,
    status: liveAccountOf(account).status,
    live_enabled: account.live_enabled,
    halted: account.halted,
    caps_currency: account.caps_currency ?? null,
    max_order_value: account.max_order_value ?? null,
    max_orders_per_day: account.max_orders_per_day ?? null,
    max_notional_per_day: account.max_notional_per_day ?? null,
    session: { present: account.session?.present ?? false, expires_at: account.session?.expires_at ?? null },
    authenticated_at: account.authenticated_at ?? null,
    updated_at: account.updated_at,
    strategy: strategyOf(account.strategy),
  };
  return { ...row, can_halt: !row.halted, connector_name: row.connector };
}

/** An account with no sign-in on the PC: no venue is asked for it (no session and never signed in, or a step is pending). A
 * halted account keeps its status "halted", so its row is looked at too. */
export function needsSignIn(head: Pick<AccountHead, "status"> & Partial<Pick<AccountHead, "session" | "authenticated_at">>): boolean {
  return head.status === "needs_auth" || (head.session !== undefined && !head.session.present && !head.authenticated_at);
}

/** The account after the PC halted it: its row as the screens hold it, with the halt applied. */
export function haltedHead<T extends Pick<AccountHead, "halted" | "status" | "can_halt" | "updated_at">>(head: T, at: string | null): T {
  return { ...head, halted: true, status: "halted", can_halt: false, updated_at: at ?? head.updated_at };
}

// ------------------------------------------------------------------------------------------------ the account

const orderOf = (order: ConnectorOrders["open_orders"][number]): OpenOrder => ({
  client_order_id: order.client_order_id,
  venue_order_id: order.venue_order_id ?? null,
  symbol: order.symbol,
  side: order.side,
  type: order.type,
  qty: order.qty,
  filled_qty: order.filled_qty,
  limit_price: order.limit_price ?? null,
  status: order.status,
  updated_at: order.updated_at,
});

const fillOf = (fill: ConnectorFill): AccountFill => ({
  fill_id: fill.fill_id,
  client_order_id: fill.client_order_id,
  symbol: fill.symbol,
  side: fill.side,
  qty: fill.qty,
  price: fill.price,
  fee: fill.fee,
  fee_currency: fill.fee_currency,
  at: fill.at,
});

/** A row of the order audit (Spec 33 D8) as far as the last order needs it. */
interface AuditLine {
  at: string;
  action: string;
  dry_run: boolean;
  sent: boolean;
  request?: { symbol?: string; side?: "BUY" | "SELL" } | null;
}

/** The newest order the audit sent (a submit row, sent, not a dry run): "Buy BTCUSDT, 12 min ago". */
export function lastOrderOf(history: readonly unknown[]): LastOrder | null {
  let last: LastOrder | null = null;
  for (const entry of history as readonly AuditLine[]) {
    const { request } = entry;
    if (entry.action === "submit" && entry.sent && !entry.dry_run && request?.symbol && request.side) {
      if (last === null || Date.parse(entry.at) >= Date.parse(last.at)) {
        last = { at: entry.at, side: request.side, symbol: request.symbol };
      }
    }
  }
  return last;
}

interface DriftData {
  audit_found?: boolean;
  alert?: { state?: DriftReport["alert"] };
  summary?: { orders?: number; sent?: number; arrival_slippage_bps?: { weighted_bps?: number | null } };
  fills?: { fill_rate?: number | null; reason?: string | null; reasons?: Record<string, string | null> } | null;
  notes?: string[];
}

/** `vt.live.drift.v1` as the account's drift block: a value it does not know stays null with its reason, never 0. */
export function driftOf(data: DriftData): DriftReport | null {
  if (data.audit_found === false) {
    return null;
  }
  const weighted = data.summary?.arrival_slippage_bps?.weighted_bps ?? null;
  const rate = data.fills?.fill_rate ?? null;
  const reason = rate === null ? (data.fills?.reasons?.fill_rate ?? data.fills?.reason ?? null) : weighted === null ? (data.notes?.[0] ?? null) : null;
  return { alert: data.alert?.state ?? "unknown", weighted_bps: weighted, fill_rate: rate, orders: data.summary?.orders ?? 0, sent: data.summary?.sent ?? 0, reason };
}

// -------------------------------------------------------------------------------------------------- the calls

export function createLiveApi(transport: Transport, deviceName: string): LiveApi {
  const rows = async (signal?: AbortSignal) => (await read<{ accounts: WireAccount[] }>(transport, argv.connectorsAccounts(), signal)).accounts;
  const accounts = async (signal?: AbortSignal): Promise<AccountHead[]> => (await rows(signal)).map(headOf);

  return {
    accounts,

    states: async (signal) => (await rows(signal)).map(liveAccountOf),

    async figures(head, signal) {
      if (needsSignIn(head)) {
        throw new ApiError({ code: "NEEDS_AUTH", message: "Sign in on the PC.", problems: [], retryable: false, command: null });
      }
      const [snapshot, orders] = await Promise.all([
        read<ConnectorSnapshot>(transport, argv.connectorsAccount(head.key), signal),
        read<ConnectorOrders>(transport, argv.connectorsOrders(head.key), signal),
      ]);
      return {
        currency: snapshot.currency,
        equity: snapshot.equity,
        open_orders: orders.open_orders.length,
        positions: snapshot.positions.length,
        last_order: lastOrderOf(orders.history),
      };
    },

    async head(key, signal) {
      const found = (await accounts(signal)).find((head) => head.key === key);
      if (!found) {
        throw new ApiError({ code: "CONNECTOR_ACCOUNT_NOT_FOUND", message: `no account '${key}'`, problems: [], retryable: false, command: "connectors accounts" });
      }
      return found;
    },

    async snapshot(key, signal) {
      const data = await read<ConnectorSnapshot>(transport, argv.connectorsAccount(key), signal);
      return { currency: data.currency, cash: data.cash, equity: data.equity, buying_power: data.buying_power, at: data.at, positions: data.positions };
    },

    async openOrders(key, signal) {
      const data = await read<ConnectorOrders>(transport, argv.connectorsOrders(key, true), signal);
      return data.open_orders.map(orderOf);
    },

    async fills(key, limit, signal) {
      // `connectors fills` lists oldest first from a cursor; walk to the head (bounded) and keep the newest.
      const all: ConnectorFill[] = [];
      let cursor: string | null = null;
      for (let pages = 0; pages < FILLS_PAGE_CAP; pages += 1) {
        const page: ConnectorFillsPage = await read<ConnectorFillsPage>(transport, argv.connectorsFills(key, cursor), signal);
        if (page.fills.length === 0) {
          break;
        }
        all.push(...page.fills);
        cursor = page.cursor;
        if (cursor === null) {
          break;
        }
      }
      return all.slice(-limit).reverse().map(fillOf);
    },

    async doctor(key, signal) {
      // `doctor` exits non-zero with a document when a check fails; that document is still the answer.
      const args = argv.connectorsDoctor(key);
      try {
        const envelope = (await transport.run(args, signal ? { signal } : undefined)) as Envelope<{ checks: DoctorCheck[] }>;
        return (envelope.data ?? unwrap(envelope)).checks;
      } catch (error) {
        throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, args));
      }
    },

    async drift(key, signal) {
      return driftOf(await read<DriftData>(transport, argv.liveDrift(key), signal));
    },

    async halt(key, signal) {
      const change = await read<HaltChange>(transport, argv.connectorsHalt(key, deviceName), signal, requestId());
      if (change.action !== "halt" || change.key !== key || change.account?.halted !== true) {
        const error = new CommandError("HALT_NOT_CONFIRMED", `The PC did not report ${key} as halted.`, ["Check the account on the PC."]);
        throw new ApiError({
          code: error.code,
          message: error.message,
          problems: error.problems.map((message) => ({ field: "", message })),
          retryable: false,
          command: "connectors halt",
        });
      }
      return { key, updated_at: change.account.updated_at ?? null };
    },
  };
}
