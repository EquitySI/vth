/** The page side of host API 2 (Spec 41 section 8.6): the two reads of the local gateway and the cache they share.
 *
 *  Only the host page calls `GET /api/v1/system/sample` and `GET /api/v1/usage/summary`; a plugin's frame has an opaque
 *  origin, no token and a content policy with `connect-src 'none'`, so it can reach neither. The answers go to the
 *  frame by `postMessage` and nowhere else. */
import { JsPluginError } from "../../api/plugins";
import { SYSTEM_METRICS, type SystemMetric, type UsageQuery } from "../protocol";

export interface SystemSample {
  at: string;
  cpu?: { percent: number; cores: number[] };
  memory?: { used: number; total: number; percent: number; swap_used: number; swap_total: number };
  disk?: { mount: string; fs: string; used: number; total: number }[];
  network?: { rx_bytes_per_s: number; tx_bytes_per_s: number };
  process?: { pid: number; cpu_percent: number; rss: number; threads: number; uptime_s: number };
}

export interface UsageRow {
  key: string;
  turns: number;
  input_tokens: number | null;
  output_tokens: number | null;
  cache_tokens: number | null;
  cost_usd: number | null;
  cost_known: boolean;
}
export interface UsageSummary {
  rows: UsageRow[];
  revision: string;
}

/** What the host reads for a plugin that holds `system.read` or `usage.read`. */
export interface LocalReads {
  /** One sample of all five metrics: the host cuts it to what a plugin asked for. */
  system: () => Promise<SystemSample>;
  usage: (query: UsageQuery) => Promise<UsageSummary>;
}

/** How long an answer is kept, so that ten tabs read once (the plan's host-side cache). */
export const SYSTEM_CACHE_MS = 1000;
export const USAGE_CACHE_MS = 5000;

/** `sample` cut to the metrics asked for, in the order of a `SystemSample`; `at` is always there. */
export function project(sample: SystemSample, metrics: readonly SystemMetric[]): SystemSample {
  const out: SystemSample = { at: sample.at };
  for (const metric of SYSTEM_METRICS) {
    if (metrics.includes(metric) && sample[metric] !== undefined) Object.assign(out, { [metric]: sample[metric] });
  }
  return out;
}

interface Entry {
  at: number;
  value: Promise<unknown>;
}
const entries = new Map<string, Entry>();

/** Forget every cached answer (a test starts clean). */
export const clearLocalCache = (): void => entries.clear();

/** One read of the gateway by the page, with the page's own header; an error answer becomes a `JsPluginError`. */
export async function readJson<T>(path: string): Promise<T> {
  const response = await fetch(path, { headers: { "X-Requested-By": "vth-web" } });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (body as { error?: { kind?: string; message?: string } } | null)?.error;
    throw new JsPluginError(error?.kind ?? "INTERNAL", error?.message ?? `the server failed (${response.status})`);
  }
  return body as T;
}

/** One read that every caller within `ttl` shares, in flight or done. A failed read is not kept. The key holds the
 *  plugin's name, so a plugin without the permission never gets an answer another plugin paid for. */
function shared<T>(key: string, ttl: number, now: () => number, read: () => Promise<T>): Promise<T> {
  const kept = entries.get(key);
  if (kept && now() - kept.at < ttl) return kept.value as Promise<T>;
  const value = read();
  const entry: Entry = { at: now(), value };
  entries.set(key, entry);
  value.catch(() => {
    if (entries.get(key) === entry) entries.delete(key);
  });
  return value;
}

export function gatewayReads(plugin: string, now: () => number = Date.now): LocalReads {
  const name = encodeURIComponent(plugin);
  return {
    system: () => shared(`system:${plugin}`, SYSTEM_CACHE_MS, now, () => readJson<SystemSample>(`/api/v1/system/sample?plugin=${name}`)),
    usage: (query) => {
      const params = new URLSearchParams({ plugin, group_by: query.group_by });
      if (query.since) params.set("since", query.since);
      if (query.until) params.set("until", query.until);
      return shared(`usage:${params.toString()}`, USAGE_CACHE_MS, now, () => readJson<UsageSummary>(`/api/v1/usage/summary?${params.toString()}`));
    },
  };
}
