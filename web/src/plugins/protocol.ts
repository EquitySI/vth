/** The wire protocol `vth.plugin.v1` of the JS plugin host API 1 (Spec 41 section 8.4): what a plugin may send and the
 *  checks the host makes before it acts. Pure: no DOM, no network. The JSON Schema of the same messages is
 *  `vector_trading/extensions/vth-plugin.schema.json`. */

export const PROTOCOL = "vth.plugin.v1";
/** At most this many bytes in a message, as JSON. */
export const MAX_MESSAGE_BYTES = 1_000_000;
/** At most this many messages in one second, per plugin. */
export const MAX_PER_SECOND = 50;
export const HISTORY_MAX = 5000;
export const MAX_SYMBOLS = 200;
export const TITLE_MAX = 80;

export type ErrorCode = "PERMISSION" | "NOT_FOUND" | "INVALID" | "RATE_LIMITED" | "TOO_LARGE" | "INTERNAL";

export type Request =
  | { id: number; method: "hello" }
  | { id: number; method: "market.datasets" }
  | { id: number; method: "market.history"; params: { dataset: string; symbols?: string[]; start?: string; end?: string; limit?: number } }
  | { id: number; method: "market.subscribe"; params: { dataset: string; symbols: string[] } }
  | { id: number; method: "market.unsubscribe"; params: { subscription: string } }
  | { id: number; method: "ui.setTitle"; params: { text: string } }
  | { id: number; method: "ui.setStatus"; params: { state: "running" | "disconnected"; detail?: string } }
  | { id: number; method: "ui.setQuery"; params: { params: Record<string, string> } };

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

/** A message of the plugin as a request, or why it is not one. Only the six methods of host API 1 exist. */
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

/** A sliding window of one second: `take(now)` is false for the 51st message inside it. */
export class RateLimit {
  private stamps: number[] = [];
  constructor(private readonly limit = MAX_PER_SECOND) {}
  take(now: number): boolean {
    this.stamps = this.stamps.filter((stamp) => now - stamp < 1000);
    if (this.stamps.length >= this.limit) return false;
    this.stamps.push(now);
    return true;
  }
}
