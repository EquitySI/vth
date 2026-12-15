/** The wire protocol `vth.plugin.v1` of the JS plugin host API 1, 2 and 3 (Spec 41 sections 8.4, 8.6 and 8.7): what a plugin
 *  may send and the checks the host makes before it acts. Pure: no DOM, no network. The JSON Schema of the same
 *  messages is `vector_trading/extensions/vth-plugin.schema.json`. */

export const PROTOCOL = "vth.plugin.v1";
/** At most this many bytes in a message, as JSON. */
export const MAX_MESSAGE_BYTES = 1_000_000;
/** At most this many messages in one second, per plugin. */
export const MAX_PER_SECOND = 50;
export const HISTORY_MAX = 5000;
export const MAX_SYMBOLS = 200;
export const TITLE_MAX = 80;

export type ErrorCode = "PERMISSION" | "NOT_FOUND" | "INVALID" | "RATE_LIMITED" | "TOO_LARGE" | "INTERNAL" | "UNAVAILABLE";

/** The metrics of `vth.system.*`, in the order of a `SystemSample`. */
export const SYSTEM_METRICS = ["cpu", "memory", "disk", "network", "process"] as const;
export type SystemMetric = (typeof SYSTEM_METRICS)[number];
/** `vth.system.subscribe`: one event per interval, from 1 second to 1 minute (default 2 seconds). */
export const INTERVAL_MIN_MS = 1000;
export const INTERVAL_MAX_MS = 60_000;
export const INTERVAL_DEFAULT_MS = 2000;
/** `vth.system.sample`: one call per second; `vth.usage.summary`: one call per 2 seconds. */
export const SYSTEM_SAMPLE_EVERY_MS = 1000;
export const USAGE_SUMMARY_EVERY_MS = 2000;
export const USAGE_GROUPS = ["day", "model", "harness"] as const;
export type UsageGroup = (typeof USAGE_GROUPS)[number];
export type UsageQuery = { group_by: UsageGroup; since?: string; until?: string };

/** The six methods of host API 2: only a plugin that declares `host_api` 2 and holds the permission is served them. */
export const LOCAL_METHODS = ["system.sample", "system.subscribe", "system.unsubscribe", "usage.summary", "usage.subscribe", "usage.unsubscribe"] as const;
export type LocalMethod = (typeof LOCAL_METHODS)[number];

/** The five methods of host API 3, the connected account read only: only a plugin that declares `host_api` 3 and holds
 *  `broker.read` is served them. There is no method that sends, changes or removes an order. */
/** The official owner: until a frame cannot reach the network outside its `connect`, only its plugins get the
 *  local data of host API 2 and the account of host API 3 (the server refuses the others too). */
export const OFFICIAL_OWNER = "equitysi";
export const BROKER_METHODS = ["broker.accounts", "broker.snapshot", "broker.quote", "broker.subscribe", "broker.unsubscribe"] as const;
export type BrokerMethod = (typeof BROKER_METHODS)[number];
/** `vth.broker.*`: one call per second per plugin; a subscription reads every 2 seconds to 1 minute. */
export const BROKER_EVERY_MS = 1000;
export const BROKER_INTERVAL_MIN_MS = 2000;
export const BROKER_INTERVAL_MAX_MS = 60_000;
const ACCOUNT_ID = /^acct-[0-9a-f]{16}$/;
const BROKER_SYMBOL = /^[A-Za-z0-9][A-Za-z0-9._/:-]{0,39}$/;

export type Request =
  | { id: number; method: "hello" }
  | { id: number; method: "market.datasets" }
  | { id: number; method: "market.history"; params: { dataset: string; symbols?: string[]; start?: string; end?: string; limit?: number } }
  | { id: number; method: "market.subscribe"; params: { dataset: string; symbols: string[] } }
  | { id: number; method: "market.unsubscribe"; params: { subscription: string } }
  | { id: number; method: "ui.setTitle"; params: { text: string } }
  | { id: number; method: "ui.setStatus"; params: { state: "running" | "disconnected"; detail?: string } }
  | { id: number; method: "ui.setQuery"; params: { params: Record<string, string> } }
  | { id: number; method: "system.sample"; params: { metrics?: SystemMetric[] } }
  | { id: number; method: "system.subscribe"; params: { metrics: SystemMetric[]; interval_ms: number } }
  | { id: number; method: "system.unsubscribe"; params: { subscription: string } }
  | { id: number; method: "usage.summary"; params: UsageQuery }
  | { id: number; method: "usage.subscribe"; params: { group_by: UsageGroup; since?: string } }
  | { id: number; method: "usage.unsubscribe"; params: { subscription: string } }
  | { id: number; method: "broker.accounts" }
  | { id: number; method: "broker.snapshot"; params: { account_id: string } }
  | { id: number; method: "broker.quote"; params: { account_id: string; symbol: string } }
  | { id: number; method: "broker.subscribe"; params: { account_id: string; interval_ms: number } }
  | { id: number; method: "broker.unsubscribe"; params: { subscription: string } };

/** What the shim reports without a request: it has no id and no answer. */
export type PluginEvent = { event: "alive" } | { event: "violation" | "error"; data: string };

export const QUERY_KEYS_MAX = 20;
export const QUERY_VALUE_MAX = 200;
export const STATUS_DETAIL_MAX = 200;
const QUERY_KEY = /^[A-Za-z0-9_-]{1,40}$/;

export type Checked = { ok: true; request: Request } | { ok: false; id: number | null; message: string };

const DATASET = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;
const ISO_UTC = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/;

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const onlyKeys = (value: Record<string, unknown>, keys: readonly string[]) => Object.keys(value).every((key) => keys.includes(key));
const isSymbols = (value: unknown, min: number): value is string[] =>
  Array.isArray(value) && value.length >= min && value.length <= MAX_SYMBOLS && value.every((item) => typeof item === "string");
const isTime = (value: unknown): value is string => typeof value === "string" && ISO_UTC.test(value) && !Number.isNaN(Date.parse(value));

/** The id of a message that has a usable one, so that a refusal can answer it. */
export function idOf(data: unknown): number | null {
  if (isObject(data) && typeof data.id === "number" && Number.isInteger(data.id) && data.id >= 1) return data.id;
  return null;
}

const isMetrics = (value: unknown): value is SystemMetric[] =>
  Array.isArray(value) &&
  value.length >= 1 &&
  value.length <= SYSTEM_METRICS.length &&
  new Set(value).size === value.length &&
  value.every((item) => (SYSTEM_METRICS as readonly unknown[]).includes(item));
const isGroup = (value: unknown): value is UsageGroup => (USAGE_GROUPS as readonly unknown[]).includes(value);

/** A method of host API 2 as a request, or why it is not one. */
function checkLocal(id: number, method: LocalMethod, params: unknown): Checked {
  const refuse = (message: string): Checked => ({ ok: false, id, message });
  switch (method) {
    case "system.sample": {
      if (params === undefined) return { ok: true, request: { id, method, params: {} } };
      if (!isObject(params) || !onlyKeys(params, ["metrics"])) return refuse("system.sample: unknown params");
      if (params.metrics !== undefined && !isMetrics(params.metrics)) return refuse(`system.sample: metrics is a non-empty subset of ${SYSTEM_METRICS.join(", ")}`);
      return { ok: true, request: { id, method, params: params.metrics === undefined ? {} : { metrics: params.metrics } } };
    }
    case "system.subscribe": {
      if (!isObject(params) || !onlyKeys(params, ["metrics", "interval_ms"])) return refuse("system.subscribe: unknown or missing params");
      if (!isMetrics(params.metrics)) return refuse(`system.subscribe: metrics is a non-empty subset of ${SYSTEM_METRICS.join(", ")}`);
      const interval = params.interval_ms ?? INTERVAL_DEFAULT_MS;
      if (!(typeof interval === "number" && Number.isInteger(interval) && interval >= INTERVAL_MIN_MS && interval <= INTERVAL_MAX_MS)) {
        return refuse(`system.subscribe: interval_ms is an integer from ${INTERVAL_MIN_MS} to ${INTERVAL_MAX_MS}`);
      }
      return { ok: true, request: { id, method, params: { metrics: params.metrics, interval_ms: interval } } };
    }
    case "usage.summary": {
      if (!isObject(params) || !onlyKeys(params, ["since", "until", "group_by"])) return refuse("usage.summary: unknown or missing params");
      if (!isGroup(params.group_by)) return refuse(`usage.summary: group_by is one of ${USAGE_GROUPS.join(", ")}`);
      if (params.since !== undefined && !isTime(params.since)) return refuse("usage.summary: since is an ISO-8601 UTC time");
      if (params.until !== undefined && !isTime(params.until)) return refuse("usage.summary: until is an ISO-8601 UTC time");
      const query: UsageQuery = { group_by: params.group_by };
      if (params.since !== undefined) query.since = params.since;
      if (params.until !== undefined) query.until = params.until;
      return { ok: true, request: { id, method, params: query } };
    }
    case "usage.subscribe": {
      if (!isObject(params) || !onlyKeys(params, ["group_by", "since"])) return refuse("usage.subscribe: unknown or missing params");
      if (!isGroup(params.group_by)) return refuse(`usage.subscribe: group_by is one of ${USAGE_GROUPS.join(", ")}`);
      if (params.since !== undefined && !isTime(params.since)) return refuse("usage.subscribe: since is an ISO-8601 UTC time");
      return { ok: true, request: { id, method, params: params.since === undefined ? { group_by: params.group_by } : { group_by: params.group_by, since: params.since } } };
    }
    case "system.unsubscribe":
    case "usage.unsubscribe":
      if (!isObject(params) || !onlyKeys(params, ["subscription"]) || typeof params.subscription !== "string") return refuse(`${method}: subscription is a string`);
      return { ok: true, request: { id, method, params: { subscription: params.subscription } } };
  }
}

/** A method of host API 3 as a request, or why it is not one. */
function checkBroker(id: number, method: BrokerMethod, params: unknown): Checked {
  const refuse = (message: string): Checked => ({ ok: false, id, message });
  const account = (value: Record<string, unknown>) => typeof value.account_id === "string" && ACCOUNT_ID.test(value.account_id);
  switch (method) {
    case "broker.accounts":
      return params === undefined || (isObject(params) && Object.keys(params).length === 0)
        ? { ok: true, request: { id, method } }
        : refuse("broker.accounts takes no params");
    case "broker.snapshot":
      if (!isObject(params) || !onlyKeys(params, ["account_id"]) || !account(params)) return refuse("broker.snapshot: account_id is an id of broker.accounts");
      return { ok: true, request: { id, method, params: { account_id: params.account_id as string } } };
    case "broker.quote":
      if (!isObject(params) || !onlyKeys(params, ["account_id", "symbol"]) || !account(params)) return refuse("broker.quote: account_id is an id of broker.accounts");
      if (typeof params.symbol !== "string" || !BROKER_SYMBOL.test(params.symbol)) return refuse("broker.quote: symbol is 1 to 40 letters, digits and . _ / : -");
      return { ok: true, request: { id, method, params: { account_id: params.account_id as string, symbol: params.symbol } } };
    case "broker.subscribe": {
      if (!isObject(params) || !onlyKeys(params, ["account_id", "interval_ms"]) || !account(params)) return refuse("broker.subscribe: account_id is an id of broker.accounts");
      const interval = params.interval_ms;
      if (!(typeof interval === "number" && Number.isInteger(interval) && interval >= BROKER_INTERVAL_MIN_MS && interval <= BROKER_INTERVAL_MAX_MS)) {
        return refuse(`broker.subscribe: interval_ms is an integer from ${BROKER_INTERVAL_MIN_MS} to ${BROKER_INTERVAL_MAX_MS}`);
      }
      return { ok: true, request: { id, method, params: { account_id: params.account_id as string, interval_ms: interval } } };
    }
    case "broker.unsubscribe":
      if (!isObject(params) || !onlyKeys(params, ["subscription"]) || typeof params.subscription !== "string") return refuse(`${method}: subscription is a string`);
      return { ok: true, request: { id, method, params: { subscription: params.subscription } } };
  }
}

/** A message of the plugin as a request, or why it is not one. Only the eight methods of host API 1, the six of host
 *  API 2 and the five of host API 3 exist; which of them a plugin is served is the host's decision. */
export function checkRequest(data: unknown): Checked {
  const id = idOf(data);
  if (!isObject(data) || data.protocol !== PROTOCOL) return { ok: false, id: null, message: "not a vth.plugin.v1 message" };
  if (id === null) return { ok: false, id: null, message: "id must be an integer of 1 or more" };
  const refuse = (message: string): Checked => ({ ok: false, id, message });
  if (!onlyKeys(data, ["protocol", "id", "method", "params"])) return refuse("unknown field in the request");
  const params = data.params;
  switch (data.method) {
    case "hello":
    case "market.datasets":
      return params === undefined || (isObject(params) && Object.keys(params).length === 0)
        ? { ok: true, request: { id, method: data.method } }
        : refuse(`${data.method} takes no params`);
    case "market.history": {
      if (!isObject(params) || !onlyKeys(params, ["dataset", "symbols", "start", "end", "limit"])) return refuse("market.history: unknown or missing params");
      if (typeof params.dataset !== "string" || !DATASET.test(params.dataset)) return refuse("market.history: dataset is not a dataset id");
      if (params.symbols !== undefined && !isSymbols(params.symbols, 0)) return refuse("market.history: symbols is a list of at most 200 names");
      if (params.start !== undefined && !isTime(params.start)) return refuse("market.history: start is an ISO-8601 UTC time");
      if (params.end !== undefined && !isTime(params.end)) return refuse("market.history: end is an ISO-8601 UTC time");
      if (params.limit !== undefined && !(typeof params.limit === "number" && Number.isInteger(params.limit) && params.limit >= 1 && params.limit <= HISTORY_MAX)) {
        return refuse(`market.history: limit is an integer from 1 to ${HISTORY_MAX}`);
      }
      return { ok: true, request: { id, method: "market.history", params: params as { dataset: string } } };
    }
    case "market.subscribe": {
      if (!isObject(params) || !onlyKeys(params, ["dataset", "symbols"])) return refuse("market.subscribe: unknown or missing params");
      if (typeof params.dataset !== "string" || !DATASET.test(params.dataset)) return refuse("market.subscribe: dataset is not a dataset id");
      if (!isSymbols(params.symbols, 1)) return refuse("market.subscribe: symbols is a list of 1 to 200 names");
      return { ok: true, request: { id, method: "market.subscribe", params: { dataset: params.dataset, symbols: params.symbols } } };
    }
    case "market.unsubscribe":
      if (!isObject(params) || !onlyKeys(params, ["subscription"]) || typeof params.subscription !== "string") return refuse("market.unsubscribe: subscription is a string");
      return { ok: true, request: { id, method: "market.unsubscribe", params: { subscription: params.subscription } } };
    case "ui.setTitle":
      if (!isObject(params) || !onlyKeys(params, ["text"]) || typeof params.text !== "string" || params.text.length > TITLE_MAX) {
        return refuse(`ui.setTitle: text is a string of at most ${TITLE_MAX} characters`);
      }
      return { ok: true, request: { id, method: "ui.setTitle", params: { text: params.text } } };
    case "ui.setStatus":
      if (!isObject(params) || !onlyKeys(params, ["state", "detail"]) || (params.state !== "running" && params.state !== "disconnected")) {
        return refuse('ui.setStatus: state is "running" or "disconnected"');
      }
      if (params.detail !== undefined && !(typeof params.detail === "string" && params.detail.length <= STATUS_DETAIL_MAX)) {
        return refuse(`ui.setStatus: detail is a string of at most ${STATUS_DETAIL_MAX} characters`);
      }
      return { ok: true, request: { id, method: "ui.setStatus", params: params as { state: "running" | "disconnected"; detail?: string } } };
    case "ui.setQuery": {
      const query = isObject(params) && onlyKeys(params, ["params"]) ? params.params : undefined;
      const entries = isObject(query) ? Object.entries(query) : null;
      if (
        entries === null ||
        entries.length > QUERY_KEYS_MAX ||
        !entries.every(([key, value]) => QUERY_KEY.test(key) && typeof value === "string" && value.length <= QUERY_VALUE_MAX)
      ) {
        return refuse(`ui.setQuery: params is an object of at most ${QUERY_KEYS_MAX} keys with string values of at most ${QUERY_VALUE_MAX} characters`);
      }
      return { ok: true, request: { id, method: "ui.setQuery", params: { params: Object.fromEntries(entries) as Record<string, string> } } };
    }
    default:
      if ((LOCAL_METHODS as readonly unknown[]).includes(data.method)) return checkLocal(id, data.method as LocalMethod, params);
      if ((BROKER_METHODS as readonly unknown[]).includes(data.method)) return checkBroker(id, data.method as BrokerMethod, params);
      return refuse("unknown method");
  }
}

/** A report of the shim, or null. */
export function checkPluginEvent(data: unknown): PluginEvent | null {
  if (!isObject(data) || data.protocol !== PROTOCOL || data.id !== undefined || !onlyKeys(data, ["protocol", "event", "data"])) return null;
  if (data.event === "alive" && data.data === undefined) return { event: "alive" };
  if ((data.event === "violation" || data.event === "error") && typeof data.data === "string" && data.data.length <= 500) {
    return { event: data.event, data: data.data };
  }
  return null;
}

/** The size of a message as JSON, or Infinity when it cannot be written as JSON. */
export function sizeOf(data: unknown): number {
  try {
    return JSON.stringify(data)?.length ?? 0;
  } catch {
    return Number.POSITIVE_INFINITY;
  }
}

/** A sliding window (one second by default): `take(now)` is false for the 51st message inside it. */
export class RateLimit {
  private stamps: number[] = [];
  constructor(
    private readonly limit = MAX_PER_SECOND,
    private readonly windowMs = 1000,
  ) {}
  take(now: number): boolean {
    this.stamps = this.stamps.filter((stamp) => now - stamp < this.windowMs);
    if (this.stamps.length >= this.limit) return false;
    this.stamps.push(now);
    return true;
  }
}
