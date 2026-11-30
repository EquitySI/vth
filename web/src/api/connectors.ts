/** Connectors through the CLI gateway (`vth connectors ...`, Spec 33, docs/cli/11_connectors.md).
 *
 *  Secrets travel only on stdin as one JSON object for `--fields-file -`. They never enter argv, a URL,
 *  a query key or storage; the auth and add calls are plain async functions (not cached mutations), so the
 *  values live in the caller's component state for the request only. */
import { useQuery } from "@tanstack/react-query";
import { type Envelope, flag, run, unwrapEnvelope } from "./cli";
import { transport } from "./transport";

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
}

export type AccountStatus = "needs_auth" | "ready" | "halted" | "live";

/** The one badge of an account: halted wins, then a missing session, then live, else ready. */
export function accountStatus(a: AccountView): AccountStatus {
  if (a.halted) return "halted";
  if (!a.session.present) return "needs_auth";
  return a.live_enabled ? "live" : "ready";
}

/** The badge tone of each status; one mapping for the list and the detail pane. */
export const STATUS_KIND: Record<AccountStatus, "down" | "warn" | "accent" | "up"> = {
  halted: "down",
  needs_auth: "warn",
  live: "accent",
  ready: "up",
};

export interface Check { name: string; ok: boolean; detail: string; fix: string }
export interface Position { symbol: string; qty: string; avg_price: string; market_price: string; market_value: string }
export interface Snapshot {
  key: string; account_id: string; environment: Environment; currency: string;
  cash: string; equity: string; buying_power: string; positions: Position[]; at: string;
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
  fill_id: string; client_order_id: string; symbol: string; side: Side; qty: string; price: string;
  fee: string; fee_currency: string; at: string;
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
const fieldsBody = (fields: Record<string, string> | undefined): string | undefined => {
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
export const removeAccount = (key: string) => run<ChangeResult>([C, "remove", key, "--yes", "--json"]);

export const accountSnapshot = (key: string) => run<Snapshot>([C, "account", key, "--json"]);
export const listInstruments = async (key: string) => (await run<{ instruments: Instrument[] }>([C, "instruments", key, "--json"])).instruments;
export const accountOrders = (key: string) => run<{ open_orders: OrderState[]; history: unknown[] }>([C, "orders", key, "--json"]);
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
