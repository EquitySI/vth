/** Connectors through the CLI gateway (`vth connectors ...`, Spec 33, docs/cli/11_connectors.md).
 *
 *  Secrets travel only on stdin as one JSON object for `--fields-file -`. They never enter argv, a URL,
 *  a query key or storage; the auth and add calls are plain async functions (not cached mutations), so the
 *  values live in the caller's component state for the request only. */
import { useQuery } from "@tanstack/react-query";
import { ApiError as DesignError } from "../design/contract/common";
import type * as Design from "../design/contract/connectors";
import type * as Orders from "../design/contract/orders";
import { type Envelope, flag, run, stream, unwrapEnvelope } from "./cli";
import { asScreenError } from "./settings";
import type { AccountStrategy } from "../design/contract/strategies";
import { type StreamHandle, type Transport, transport } from "./transport";

export type FieldKind = "text" | "password" | "secret" | "otp" | "select";
export type Environment = "SANDBOX" | "LIVE";

export interface FieldSpec {
  name: string;
  label: string;
  kind: FieldKind;
  required: boolean;
  secret: boolean;
  pattern?: string | null;
  help: string;
  placeholder: string;
  default?: string | null;
  options: string[];
}

export interface AuthStep {
  id: string;
  kind: "credentials" | "challenge" | "complete";
  title: string;
  description: string;
  fields: FieldSpec[];
  expires_at?: string | null;
  hint?: string | null;
}

export interface Capabilities {
  markets: string[];
  order_types: ("MARKET" | "LIMIT")[];
  tifs: string[];
  environments: Environment[];
  supports_cancel: boolean;
  supports_partial_fill: boolean;
  supports_stream: boolean;
  instrument_source: string;
  notes: string;
}

export interface Descriptor {
  id: string;
  name: string;
  version: string;
  description: string;
  fields: FieldSpec[];
  auth_steps: AuthStep[];
  capabilities: Capabilities;
  /** Spec 34 section 12.3: `halves`, `kind`, `venue`, `installed` and `install`; an older server leaves them out. */
  halves?: { environment: Environment; side: "core" | "external"; module: string; version: string }[];
  kind?: "sandbox" | "live" | "test";
  venue?: string;
  installed?: boolean;
  install?: string | null;
  /** Who made it; an older server leaves these out. */
  owner?: string | null;
  tier?: "official" | "community";
  /** Why its plugin could not be loaded: the row stands for the plugin, not for a connector. */
  error?: string | null;
}

export interface AccountView {
  key: string;
  connector: string;
  account: string;
  environment: Environment;
  version: number;
  fields: { name: string; present: boolean; secret: boolean; required: boolean; fingerprint?: string | null; source?: string | null }[];
  session: { present: boolean; expires_at?: string | null };
  pending?: { step_id: string; started_at: string; expires_at?: string | null } | null;
  authenticated_at?: string | null;
  live_enabled: boolean;
  max_order_value?: string | null;
  max_orders_per_day?: number | null;
  max_notional_per_day?: string | null;
  /** The currency the caps are amounts in; `null` (or absent on an older server) until it is set. */
  caps_currency?: string | null;
  created_at: string;
  updated_at: string;
  halted: boolean;
  /** The version the account runs (Spec 16 section 18.18); absent on an older server. */
  strategy?: AccountStrategy | null;
  /** Why no installed connector serves it, and the plugin that would; null (or absent on an older server) when one does. */
  unavailable?: Design.AccountUnavailable | null;
  /** What its last `connectors doctor` found (`connectors accounts`); absent on an older server. */
  health?: { state: Design.AccountHealth; at: string | null; ok: boolean | null; failed: string[] } | null;
}

export type AccountStatus = Design.AccountStatus;

/** The one badge of an account: a connector that is gone wins, then halted, then a missing session, then live, else ready. */
export function accountStatus(a: AccountView): AccountStatus {
  if (a.unavailable) return "unavailable";
  if (a.halted) return "halted";
  if (!a.session.present) return "needs_auth";
  return a.live_enabled ? "live" : "ready";
}

/** The badge tone of each status; one mapping for the list and the detail pane. */
export const STATUS_KIND: Record<AccountStatus, "down" | "warn" | "accent" | "up"> = {
  unavailable: "warn",
  halted: "down",
  needs_auth: "warn",
  live: "accent",
  ready: "up",
};

export interface Check { name: string; ok: boolean; detail: string; fix: string }
export type Position = Design.AccountPosition;
export interface Snapshot {
  key: string; account_id: string; environment: Environment; currency: string;
  cash: string; equity: string; buying_power: string; positions: Position[]; at: string;
  totals?: Design.AccountTotals | null; day?: Design.AccountDay | null;
}
export interface Instrument {
  symbol: string; base: string; quote: string; kind: string; market: string;
  tick_size: string; step_size: string; min_qty: string; max_qty: string; min_notional: string;
}
export type Side = "BUY" | "SELL";
export type OrderType = "MARKET" | "LIMIT";
export interface OrderRequest {
  client_order_id: string; symbol: string; side: Side; type: OrderType; qty: string;
  limit_price?: string | null; tif?: string; reduce_only?: boolean; note?: string;
}
export interface OrderAck { client_order_id: string; venue_order_id?: string | null; status: string; submitted_at: string; warnings: string[]; duplicate: boolean }
export interface OrderState {
  client_order_id: string; venue_order_id?: string | null; symbol: string; side: Side; type: OrderType;
  qty: string; filled_qty: string; avg_fill_price?: string | null; limit_price?: string | null;
  status: string; updated_at: string; reject_reason?: string | null;
}
export interface Fill {
  fill_id: string; client_order_id: string; symbol: string; side: Side; qty: string;
  /** `null`: the venue gave none for this fill. */
  price: string | null; fee: string | null;
  fee_currency: string; at: string;
  /** `order`: the venue lists no executions, so the fill was taken from the order itself; absent for an execution. */
  source?: string | null;
}
export type PriceSource = "limit" | "bid" | "ask" | "reference_price";
/** The service's own valuation (Spec 33 D8). Decimals stay strings exactly as the service wrote them;
 *  a key an older server leaves out reads as `null`. */
export interface Risk {
  ok: boolean;
  cap?: string | null;
  currency?: string | null;
  order_value?: string | null;
  price?: string | null;
  price_source?: PriceSource | null;
  quote?: { bid: string; ask: string; at: string } | null;
  checks: { name: string; ok: boolean; detail: string }[];
}
export interface OrderResult {
  key: string; environment: Environment; dry_run: boolean; would_submit: boolean; request: OrderRequest;
  risk: Risk;
  problems: { field: string; message: string }[]; ack?: OrderAck | null; duplicate: boolean;
}
export interface AuthResult { key: string; authenticated: boolean; step?: AuthStep | null; account: AccountView }
export interface ChangeResult { action: string; key: string; account?: AccountView | null }

export const keys = {
  all: ["connectors"] as const,
  list: () => ["connectors", "list"] as const,
  accounts: () => ["connectors", "accounts"] as const,
  snapshot: (key: string) => ["connectors", "snapshot", key] as const,
  doctor: (key: string) => ["connectors", "doctor", key] as const,
  orders: (key: string) => ["connectors", "orders", key] as const,
  fills: (key: string) => ["connectors", "fills", key] as const,
  instruments: (key: string) => ["connectors", "instruments", key] as const,
};

/** Fields as the JSON object a `--fields-file -` reads; empty values are left out. */
export const fieldsBody = (fields: Record<string, string> | undefined): string | undefined => {
  const given = Object.fromEntries(Object.entries(fields ?? {}).filter(([, v]) => v !== ""));
  return Object.keys(given).length ? JSON.stringify(given) : undefined;
};

const C = "connectors";

export const listConnectors = async () => (await run<{ connectors: Descriptor[] }>([C, "list", "--json"])).connectors;
export const listAccounts = async () => (await run<{ accounts: AccountView[] }>([C, "accounts", "--json"])).accounts;

export const addAccount = async (connector: string, account: string, env: "sandbox" | "live", fields?: Record<string, string>) => {
  const body = fieldsBody(fields);
  const out = await run<ChangeResult>([C, "add", connector, "--account", account, "--env", env, ...(body ? ["--fields-file", "-"] : []), "--json"], body);
  return out.key;
};

/** Completes the pending step (the values go on stdin) and returns the next one. */
export const authAccount = (key: string, fields?: Record<string, string>) => {
  const body = fieldsBody(fields);
  return run<AuthResult>([C, "auth", key, ...(body ? ["--fields-file", "-"] : []), "--json"], body);
};

/** A cap the enable form accepts: a plain non-negative decimal, kept as typed. */
export const CAP_PATTERN = /^\d+(\.\d+)?$/;
/** A caps currency the service accepts: 2 to 10 of A-Z and 0-9 (it stores it upper-case). */
export const CURRENCY_PATTERN = /^[A-Z0-9]{2,10}$/;

/** Each value is checked before it goes out, and goes as `--name=value`, so no typed text can become a flag. */
export const enableAccount = (key: string, maxOrderValue: string, capsCurrency: string, live: boolean) => {
  if (!CAP_PATTERN.test(maxOrderValue)) throw new Error(`max order value '${maxOrderValue}' is not a decimal`);
  if (!CURRENCY_PATTERN.test(capsCurrency)) throw new Error(`caps currency '${capsCurrency}' is not 2 to 10 of A-Z and 0-9`);
  return run<ChangeResult>([
    C, "enable", key, `--max-order-value=${maxOrderValue}`, `--caps-currency=${capsCurrency}`,
    ...flag("live", live), ...flag("i-understand-live-risk", live), "--json",
  ]);
};
export const disableAccount = (key: string) => run<ChangeResult>([C, "disable", key, "--json"]);
/** The reason goes as one `--reason=text` argument, so typed text cannot become a flag. */
export const haltAccount = (key: string, reason?: string) => run<ChangeResult>([C, "halt", key, ...(reason ? [`--reason=${reason}`] : []), "--json"]);
export const resumeAccount = (key: string) => run<ChangeResult>([C, "resume", key, "--json"]);

export const accountSnapshot = (key: string) => run<Snapshot>([C, "account", key, "--json"]);

/** The servers of this page that refuse `--day`: they are not asked again. */
const refusesDay = new WeakSet<Transport>();
/** The server refused the option itself, before any read: an older vth does not know it (`USAGE`), and a paired computer
 * may not use it (403). */
function isDayRefusal(error: unknown): boolean {
  const { code, message } = asScreenError(error).view;
  return code === "USAGE" || message === "the gateway failed (403)";
}

/** The account with its trading day (`--day`), or without it from a server that refuses the option. */
export async function accountWithDay(key: string, call: (argv: string[]) => Promise<Snapshot> = (argv) => run<Snapshot>([...argv, "--json"])): Promise<Snapshot> {
  const server = await transport();
  if (!refusesDay.has(server)) {
    try {
      return await call([C, "account", key, "--day"]);
    } catch (error) {
      if (!isDayRefusal(error)) throw error;
      refusesDay.add(server);
    }
  }
  return call([C, "account", key]);
}
export const listInstruments = async (key: string) => (await run<{ instruments: Instrument[] }>([C, "instruments", key, "--json"])).instruments;
/** An order the service handed to the venue and has no result for (Spec 33 section 5.7). A line of the send journal that a
 * person wrote may hold the id alone. */
export interface UnknownOrder {
  at: string;
  client_order_id: string;
  state: "result unknown" | "at_venue" | "not_at_venue" | "day_over" | "by_person";
  symbol?: string | null;
  side?: "BUY" | "SELL" | null;
  type?: "MARKET" | "LIMIT" | null;
  qty?: string | null;
  limit_price?: string | null;
  settled_at?: string | null;
}
/** `unknown` is left out by an older vth. */
export const accountOrders = (key: string) => run<{ open_orders: OrderState[]; history: unknown[]; unknown?: UnknownOrder[] }>([C, "orders", key, "--json"]);
export const accountFills = (key: string) => run<{ fills: Fill[]; cursor?: string | null }>([C, "fills", key, "--json"]);

/** `doctor` exits 3 with a document when a check fails; that document is still the answer. */
export async function accountDoctor(key: string): Promise<{ key: string; ok: boolean; checks: Check[] }> {
  const envelope = (await (await transport()).run([C, "doctor", key, "--json"])) as Envelope<{ key: string; ok: boolean; checks: Check[] }>;
  if (envelope.data) return envelope.data;
  return unwrapEnvelope(envelope);
}

/** A dry run unless `live`; the order goes on stdin. The service prices it; the page passes no price of its own. */
export const submitOrder = (key: string, order: OrderRequest, live: boolean) =>
  run<OrderResult>([C, "submit", key, "--order", "-", ...flag("live", live), "--json"], JSON.stringify(order));

export const useConnectors = () => useQuery({ queryKey: keys.list(), queryFn: listConnectors });
export const useConnectorAccounts = (connector?: string) =>
  useQuery({ queryKey: keys.accounts(), queryFn: listAccounts, select: (all) => (connector ? all.filter((a) => a.connector === connector) : all) });
export const useAccountSnapshot = (key: string, enabled = true) => useQuery({ queryKey: keys.snapshot(key), queryFn: () => accountSnapshot(key), enabled, retry: false });
export const useAccountOrders = (key: string, enabled = true) => useQuery({ queryKey: keys.orders(key), queryFn: () => accountOrders(key), enabled, retry: false });
export const useAccountFills = (key: string, enabled = true) => useQuery({ queryKey: keys.fills(key), queryFn: () => accountFills(key), enabled, retry: false });
export const useAccountDoctor = (key: string) => useQuery({ queryKey: keys.doctor(key), queryFn: () => accountDoctor(key), retry: false });
export const useInstruments = (key: string, enabled = true) => useQuery({ queryKey: keys.instruments(key), queryFn: () => listInstruments(key), enabled, retry: false });

/** The local mirror of the parts of `ORDER_CONSTRAINT` (Spec 33 D10) that need no price: tick, step and
 *  min/max quantity. `price` is the limit price of a LIMIT order. The page values no order: the minimum
 *  notional needs the trusted price only the service has (a SELL LIMIT is valued at `max(limit, bid)`),
 *  so the dry run checks it. */
export function checkOrder(i: Instrument, type: OrderType, qty: string, price: string): { field: string; message: string }[] {
  const problems: { field: string; message: string }[] = [];
  const q = dec(qty);
  const p = dec(price);
  if (!q || q.n <= 0n) problems.push({ field: "qty", message: "quantity must be a positive decimal" });
  if (type === "LIMIT" && (!p || p.n <= 0n)) problems.push({ field: "limit_price", message: "a limit order needs a positive price" });
  if (problems.length) return problems;
  const step = dec(i.step_size);
  const tick = dec(i.tick_size);
  const minQty = dec(i.min_qty);
  const maxQty = dec(i.max_qty);
  if (q && step && step.n > 0n && !divisible(q, step)) problems.push({ field: "qty", message: `quantity must be a multiple of ${i.step_size}` });
  if (q && minQty && cmp(q, minQty) < 0) problems.push({ field: "qty", message: `quantity is below the minimum ${i.min_qty}` });
  if (q && maxQty && maxQty.n > 0n && cmp(q, maxQty) > 0) problems.push({ field: "qty", message: `quantity is above the maximum ${i.max_qty}` });
  if (type === "LIMIT" && p && tick && tick.n > 0n && !divisible(p, tick)) problems.push({ field: "limit_price", message: `price must be a multiple of ${i.tick_size}` });
  return problems;
}

interface Dec { n: bigint; s: number }
function dec(text: string | null | undefined): Dec | null {
  const t = (text ?? "").trim();
  if (!/^\d+(\.\d+)?$/.test(t)) return null;
  const [whole, frac = ""] = t.split(".");
  return { n: BigInt(whole + frac), s: frac.length };
}
function align(a: Dec, b: Dec): [bigint, bigint] {
  const s = Math.max(a.s, b.s);
  return [a.n * 10n ** BigInt(s - a.s), b.n * 10n ** BigInt(s - b.s)];
}
function cmp(a: Dec, b: Dec): number {
  const [x, y] = align(a, b);
  return x < y ? -1 : x > y ? 1 : 0;
}
function divisible(a: Dec, b: Dec): boolean {
  const [x, y] = align(a, b);
  return x % y === 0n;
}

// -- the calls of the design's screens ------------------------------------------------------------------------
//
// The account center, the account detail, the halt sheet and the order ticket read and write only through the
// commands above: `connectors list`, `show`, `accounts`, `add`, `auth`, `account`, `orders`, `fills`, `doctor`, `halt`,
// `resume`, `instruments`, `submit` and `cancel`, and `live drift`. Money stays the string the command wrote.

/** A failed command as a screen reads it. The `problems` of a refusal keep their `field` (Spec 33 D8). */
export async function commandCall<T>(argv: string[], stdin?: string): Promise<T> {
  let envelope: Envelope<T>;
  try {
    envelope = (await (await transport()).run(argv, stdin)) as Envelope<T>;
  } catch (error) {
    throw asScreenError(error, argv.slice(0, 2).join(" "));
  }
  if (envelope.ok && envelope.data !== undefined) return envelope.data;
  const error = envelope.error;
  const raw = (error?.details?.problems ?? []) as unknown[];
  const problems = raw.map((entry) =>
    typeof entry === "string"
      ? { field: "", message: entry }
      : { field: String((entry as { field?: unknown }).field ?? ""), message: String((entry as { message?: unknown }).message ?? "") },
  );
  const code = error?.code ?? "ERROR";
  throw new DesignError({
    code,
    message: error?.message ?? "the command failed",
    problems,
    retryable: ["NETWORK", "TIMEOUT", "CONNECTOR_RATE_LIMITED"].includes(code),
    command: argv.slice(0, 2).join(" "),
  });
}

const connectorInfo = (d: Descriptor): Design.ConnectorInfo => ({
  id: d.id,
  name: d.name,
  description: d.description,
  capabilities: { environments: d.capabilities.environments, order_types: d.capabilities.order_types },
  halves: d.halves ?? [],
  kind: d.kind ?? "test",
  venue: d.venue ?? d.id,
  installed: d.installed ?? true,
  install: d.install ?? null,
});

/** The account as the account center holds it: its one status badge and its limits, as the command wrote them. */
export const accountRow = (a: AccountView): Design.AccountRow => ({
  key: a.key,
  connector: a.connector,
  account: a.account,
  environment: a.environment,
  status: accountStatus(a),
  live_enabled: a.live_enabled,
  halted: a.halted,
  caps_currency: a.caps_currency ?? null,
  max_order_value: a.max_order_value ?? null,
  max_orders_per_day: a.max_orders_per_day ?? null,
  max_notional_per_day: a.max_notional_per_day ?? null,
  session: { present: a.session.present, expires_at: a.session.expires_at ?? null },
  authenticated_at: a.authenticated_at ?? null,
  updated_at: a.updated_at,
  strategy: a.strategy ?? null,
  health: a.health?.state ?? "unchecked",
  unavailable: a.unavailable ?? null,
});

const accountHead = (row: Design.AccountRow, connectors: readonly Design.ConnectorInfo[]): Design.AccountHead => ({
  ...row,
  can_halt: !row.halted,
  connector_name: connectors.find((c) => c.id === row.connector)?.name ?? row.connector,
});

const readList = async (): Promise<Design.ConnectorsList> => {
  const data = await commandCall<{ connectors: Descriptor[]; venues?: Design.VenueRow[] }>([C, "list"]);
  return { connectors: data.connectors.map(connectorInfo), venues: data.venues ?? [] };
};
const readAccounts = async () => (await commandCall<{ accounts: AccountView[] }>([C, "accounts"])).accounts.map(accountRow);

const readHead = async (key: string): Promise<Design.AccountHead> => {
  const [list, rows] = await Promise.all([readList(), readAccounts()]);
  const row = rows.find((candidate) => candidate.key === key);
  if (!row) {
    throw new DesignError({ code: "CONNECTOR_ACCOUNT_NOT_FOUND", message: `no account '${key}'`, problems: [], retryable: false, command: "connectors accounts" });
  }
  return accountHead(row, list.connectors);
};

/** How often the open screens read `connectors accounts` again for a status that changed elsewhere (a halt from the phone). */
export const WATCH_MS = 15_000;

/** Reads `connectors accounts` on a timer and reports each account whose status or halt changed. Returns the stop.
 * It reads the PC only; it never calls a venue. */
export function watchAccounts(onChange: (row: Design.AccountRow) => void, every = WATCH_MS): () => void {
  let known = new Map<string, string>();
  let stopped = false;
  const read = async (first: boolean) => {
    try {
      const rows = await readAccounts();
      if (stopped) return;
      const next = new Map(rows.map((row) => [row.key, `${row.status}|${row.halted}`] as const));
      if (!first) {
        for (const row of rows) {
          const before = known.get(row.key);
          if (before !== undefined && before !== next.get(row.key)) onChange(row);
        }
      }
      known = next;
    } catch {
      /* the next read tries again; the screen keeps what it shows */
    }
  };
  void read(true);
  const timer = setInterval(() => void read(false), every);
  return () => {
    stopped = true;
    clearInterval(timer);
  };
}

/** The account center's calls (`ConnectorsApi` of the design's contract). */
export const connectorsApi: Design.ConnectorsApi = {
  list: () => readList(),
  accounts: () => readAccounts(),
  async form(connector) {
    const d = await commandCall<Descriptor>([C, "show", connector]);
    return {
      fields: d.fields.map((f) => ({ name: f.name, label: f.label, kind: f.kind, required: f.required, secret: f.secret, pattern: f.pattern ?? null, help: f.help, placeholder: f.placeholder, options: f.options, default: f.default ?? null })),
      note: null,
    };
  },
  async addAccount(request) {
    // The connector decides the environment (Spec 34 section 12.2): no `--env`. Secrets go on stdin only.
    const body = fieldsBody(request.fields);
    const done = await commandCall<ChangeResult>([C, "add", request.connector, "--account", request.account, ...(body ? ["--fields-file", "-"] : [])], body);
    if (done.account) return accountRow(done.account);
    const row = (await readAccounts()).find((candidate) => candidate.key === done.key);
    if (!row) throw new DesignError({ code: "ERROR", message: `'${done.key}' was added but is not listed`, problems: [], retryable: true, command: "connectors accounts" });
    return row;
  },
  subscribe: (onEvent) => watchAccounts((row) => onEvent({ type: "account_status", key: row.key, status: row.status, halted: row.halted, updated_at: row.updated_at })),
};

const snapshotOf = (s: Snapshot): Design.AccountSnapshot => ({ currency: s.currency, cash: s.cash, equity: s.equity, buying_power: s.buying_power, at: s.at, positions: s.positions, totals: s.totals ?? null, day: s.day ?? null });

const openOrderOf = (o: OrderState): Design.OpenOrder => ({
  client_order_id: o.client_order_id,
  venue_order_id: o.venue_order_id ?? null,
  symbol: o.symbol,
  side: o.side,
  type: o.type,
  qty: o.qty,
  filled_qty: o.filled_qty,
  limit_price: o.limit_price ?? null,
  status: o.status,
  updated_at: o.updated_at,
});

const readOpenOrders = async (key: string) => (await commandCall<{ open_orders: OrderState[] }>([C, "orders", key, "--open"])).open_orders.map(openOrderOf);

/** `vt.live.drift.v1` as the account's drift block: a value it does not know stays `null` with its reason, never 0. */
interface DriftData {
  audit_found?: boolean;
  alert?: { state?: "ok" | "alert" | "unknown" };
  summary?: { orders?: number; sent?: number; arrival_slippage_bps?: { weighted_bps?: number | null } };
  fills?: { fill_rate?: number | null; reason?: string | null; reasons?: Record<string, string | null> } | null;
  notes?: string[];
}
export function driftOf(data: DriftData): Design.DriftReport | null {
  if (data.audit_found === false) return null;
  const weighted = data.summary?.arrival_slippage_bps?.weighted_bps ?? null;
  const rate = data.fills?.fill_rate ?? null;
  const reason = rate === null ? (data.fills?.reasons?.fill_rate ?? data.fills?.reason ?? null) : weighted === null ? (data.notes?.[0] ?? null) : null;
  return { alert: data.alert?.state ?? "unknown", weighted_bps: weighted, fill_rate: rate, orders: data.summary?.orders ?? 0, sent: data.summary?.sent ?? 0, reason };
}

const PARTS: readonly Design.AccountPart[] = ["orders", "account"];

/** `connectors watch KEY` as a stream. It takes the names of the parts from an event and nothing else. */
const watchAccount: Design.AccountDetailApi["watch"] = (key, onChanged, onEnd) => {
  let left = false;
  let handle: StreamHandle | null = null;
  const follow = async (): Promise<boolean> => {
    handle = await stream([C, "watch", key], (event) => {
      if (left) {
        // The app can cancel a command only once it has said its id.
        if (event.event === "start") handle?.cancel();
      } else if (event.event === "changed" && Array.isArray(event.parts)) {
        const named = event.parts as unknown[];
        const parts = PARTS.filter((part) => named.includes(part));
        if (parts.length > 0) onChanged(parts);
      }
    });
    if (left) handle.cancel();
    const { error } = await handle.done;
    return !(error?.code === "CONNECTOR_CONFIG" && error.details?.field === "supports_stream");
  };
  // A connection that broke is no error for the page: it goes on without the stream.
  void follow()
    .catch(() => true)
    .then((streams) => {
      if (!left) onEnd(streams);
    });
  return () => {
    left = true;
    handle?.cancel();
  };
};

/** The account detail's calls (`AccountDetailApi`): each read loads and fails on its own. */
export const accountDetailApi: Design.AccountDetailApi = {
  head: (key) => readHead(key),
  async snapshot(key) {
    return snapshotOf(await accountWithDay(key, (argv) => commandCall<Snapshot>(argv)));
  },
  openOrders: (key) => readOpenOrders(key),
  async fills(key, limit) {
    // One page of `connectors fills`, the newest first.
    const page = await commandCall<{ fills: Fill[] }>([C, "fills", key]);
    return [...page.fills].sort((a, b) => (a.at < b.at ? 1 : a.at > b.at ? -1 : 0)).slice(0, limit);
  },
  async doctor(key) {
    // `doctor` exits 3 with a document when a check fails; that document is still the answer.
    const envelope = (await (await transport()).run([C, "doctor", key])) as Envelope<{ checks: Check[] }>;
    return (envelope.data ?? (await commandCall<{ checks: Check[] }>([C, "doctor", key]))).checks;
  },
  async drift(key) {
    return driftOf(await commandCall<DriftData>(["live", "drift", key]));
  },
  halt: (key) => haltedHead(key, "halt"),
  resume: (key) => haltedHead(key, "resume"),
  subscribe: (key, onEvent) =>
    watchAccounts((row) => {
      void readHead(key).then((head) => {
        if (row.key === key) onEvent({ type: "status", head });
      }, () => undefined);
    }),
  watch: watchAccount,
};

/** `connectors halt KEY` or `resume KEY`: the answer is the account as it is now. */
async function haltedHead(key: string, action: "halt" | "resume"): Promise<Design.AccountHead> {
  const done = await commandCall<ChangeResult>([C, action, key]);
  const list = await readList();
  if (done.account) return accountHead(accountRow(done.account), list.connectors);
  return readHead(key);
}

/** The halt sheet's one call: `["connectors", "halt", KEY]`. It never resumes. */
export const haltApi = { halt: (key: string) => haltedHead(key, "halt") };

/** `connectors remove KEY --yes`: the page asked first. The account and its stored credentials go; the venue hears nothing. */
export const removeApi = {
  async remove(key: string): Promise<void> {
    await commandCall<ChangeResult>([C, "remove", key, "--yes"]);
  },
};

// -- sign-in: the venue's own steps, one `connectors auth` per step ---------------------------------------------------

export interface SignInStep {
  id: string;
  kind: AuthStep["kind"];
  title: string;
  description: string;
  fields: Design.ConnectorField[];
  hint: string | null;
}

export interface SignInAnswer {
  authenticated: boolean;
  step: SignInStep | null;
}

const fieldOf = (f: FieldSpec): Design.ConnectorField => ({ name: f.name, label: f.label, kind: f.kind, required: f.required, secret: f.secret || f.kind === "password" || f.kind === "secret", pattern: f.pattern ?? (f.kind === "otp" ? "^[0-9]{6}$" : null), help: f.help, placeholder: f.placeholder, options: f.options ?? [], default: f.default ?? null });
const stepOf = (s: AuthStep): SignInStep => ({ id: s.id, kind: s.kind, title: s.title, description: s.description, fields: s.fields.map(fieldOf), hint: s.hint ?? null });

export interface SignInApi {
  /** The step the account waits at, or null when none is pending. */
  pending: (key: string) => Promise<SignInStep | null>;
  /** `connectors auth KEY` with the values typed for the step (on stdin only): the next step, or authenticated. */
  step: (key: string, fields?: Record<string, string>) => Promise<SignInAnswer>;
}

/** The step of its sign-in an account waits at, as its connector declares it with the end of this one; null when none is
 * pending. It only reads: nothing is sent to the venue. */
export async function pendingStep(key: string): Promise<AuthStep | null> {
  const [accounts, list] = await Promise.all([commandCall<{ accounts: AccountView[] }>([C, "accounts"]), commandCall<{ connectors: Descriptor[] }>([C, "list"])]);
  const account = accounts.accounts.find((a) => a.key === key);
  const waiting = account?.pending?.step_id;
  const step = waiting ? list.connectors.find((d) => d.id === account?.connector)?.auth_steps.find((s) => s.id === waiting) : undefined;
  return step ? { ...step, expires_at: account?.pending?.expires_at ?? step.expires_at ?? null } : null;
}

export const signInApi: SignInApi = {
  async pending(key) {
    const step = await pendingStep(key);
    return step ? stepOf(step) : null;
  },
  async step(key, fields) {
    const body = fieldsBody(fields);
    const result = await commandCall<AuthResult>([C, "auth", key, ...(body ? ["--fields-file", "-"] : [])], body);
    return { authenticated: result.authenticated || !result.step, step: result.step && !result.authenticated ? stepOf(result.step) : null };
  },
};

// -- the order ticket ----------------------------------------------------------------------------------------------

const auditFile = (key: string) => `connectors/${key.replace(":", "-")}.orders.jsonl`;

/** The audit row the service wrote for one submit, as the ticket shows it. */
const auditOf = (key: string, order: OrderRequest, result: OrderResult, dryRun: boolean): Orders.AuditLine => ({
  action: "submit",
  client_order_id: order.client_order_id,
  at: result.ack?.submitted_at ?? new Date().toISOString(),
  dry_run: dryRun,
  sent: !dryRun && result.ack !== null && result.ack !== undefined && !result.ack.duplicate,
  order_value: result.risk.order_value ?? null,
  currency: result.risk.currency ?? null,
  price_source: result.risk.price_source ?? null,
  file: auditFile(key),
});

const requestOf = (draft: Orders.OrderDraft): OrderRequest => ({
  client_order_id: draft.client_order_id,
  symbol: draft.symbol,
  side: draft.side,
  type: draft.type,
  qty: draft.qty,
  ...(draft.type === "LIMIT" ? { limit_price: draft.limit_price } : {}),
  tif: "DAY",
});

const sendOrder = (key: string, order: OrderRequest, live: boolean) =>
  commandCall<OrderResult>([C, "submit", key, "--order", "-", ...flag("live", live)], JSON.stringify(order));

/** The order ticket's calls (`OrdersApi`). A dry run sends nothing; Send is `submit --live` of exactly the dry run's order. */
export const ordersApi: Orders.OrdersApi = {
  account: (key) => readHead(key),
  async instruments(key, query) {
    const data = await commandCall<{ instruments: Instrument[] }>([C, "instruments", key, `--search=${query}`]);
    return data.instruments;
  },
  openOrders: (key) => readOpenOrders(key),
  async dryRun(key, draft) {
    const order = requestOf(draft);
    const result = await sendOrder(key, order, false);
    const { risk } = result;
    return {
      dry_run: {
        would_submit: result.would_submit,
        problems: result.problems ?? [],
        risk: { ok: risk.ok, currency: risk.currency ?? null, cap: risk.cap ?? null, order_value: risk.order_value ?? null, price_source: risk.price_source ?? null, checks: risk.checks ?? [] },
      },
      audit: auditOf(key, order, result, true),
    };
  },
  async submit(key, draft) {
    const order = requestOf(draft);
    const result = await sendOrder(key, order, true);
    if (!result.ack) {
      throw new DesignError({ code: "ORDER_NOT_SENT", message: "the service sent no order", problems: result.problems ?? [], retryable: false, command: "connectors submit" });
    }
    return { result: { status: result.ack.status, duplicate: result.ack.duplicate, venue_order_id: result.ack.venue_order_id ?? null }, audit: auditOf(key, order, result, false) };
  },
  async cancel(key, clientOrderId) {
    const done = await commandCall<{ canceled: boolean }>([C, "cancel", key, `--client-order-id=${clientOrderId}`]);
    if (!done.canceled) {
      throw new DesignError({ code: "ORDER_NOT_CANCELED", message: `the venue did not cancel ${clientOrderId}`, problems: [], retryable: false, command: "connectors cancel" });
    }
    return {
      client_order_id: clientOrderId,
      status: "CANCELED",
      audit: { action: "cancel", client_order_id: clientOrderId, at: new Date().toISOString(), dry_run: false, sent: true, order_value: null, currency: null, price_source: null, file: auditFile(key) },
    };
  },
  subscribe: (key, onEvent) =>
    watchAccounts((row) => {
      void readHead(key).then((head) => {
        if (row.key === key) onEvent({ type: "status", head });
      }, () => undefined);
    }),
};
