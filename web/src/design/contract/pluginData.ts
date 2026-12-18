import type { JsPlugin, JsPluginRun } from "./jsPlugins";
import { OFFICIAL_OWNER, jsPluginId, ownerOf, slugOf } from "./pluginIds";

// What the host gives the four essential plugins (PLG-05, the accepted plan answers 3 and 4): host API 2's local
// data, `vth.system.*` and `vth.usage.*`, the market board's rows and the movers of one websocket. The screens only
// read. Mock addresses are written without their scheme except a plugin's `connect` origins.
//
// GAP (PLG-05, vth#782): answer 3 gives `SystemSample` and `UsageRow` but not which of their fields may be null. This
// design assumes a metric group is null when the OS refuses it or the caller did not ask for it, and that the network
// rates are null in the first sample (a rate needs two readings): the plugin writes "unknown", never 0.

/** The plugins that are built in this slice; any other name is a plugin that is not installed. */
export const ESSENTIAL_NAMES = ["system-monitor", "usage-cost", "market-board", "crypto-movers"] as const;
export type EssentialName = (typeof ESSENTIAL_NAMES)[number];

export function isEssentialName(name: string): name is EssentialName {
  return (ESSENTIAL_NAMES as readonly string[]).includes(name);
}

/** The id of each essential plugin (PLG-25): all four are published by the official owner, so their id is
 * `equitysi/<name>`. The name stays what `EssentialData.kind` and the plugin's own data are keyed by. */
export const ESSENTIAL_IDS: Readonly<Record<EssentialName, string>> = {
  "system-monitor": jsPluginId(OFFICIAL_OWNER, "system-monitor"),
  "usage-cost": jsPluginId(OFFICIAL_OWNER, "usage-cost"),
  "market-board": jsPluginId(OFFICIAL_OWNER, "market-board"),
  "crypto-movers": jsPluginId(OFFICIAL_OWNER, "crypto-movers"),
};

/** The essential plugin an id names, or null: a plugin of another owner with the same slug is not one of them. */
export function essentialNameOf(id: string): EssentialName | null {
  const name = slugOf(id);
  return ownerOf(id) === OFFICIAL_OWNER && isEssentialName(name) ? name : null;
}

// ---- system-monitor: `vth.system.sample()` and `vth.system.subscribe` ----

/** Intervals the person may pick: `interval_ms` is 1,000 to 60,000 in the host API; the plugin offers these four. */
export const SYSTEM_INTERVALS_S = [1, 2, 5, 10] as const;
export type SystemIntervalS = (typeof SYSTEM_INTERVALS_S)[number];
export const DEFAULT_SYSTEM_INTERVAL_S: SystemIntervalS = 2;

export interface SystemDisk {
  mount: string;
  fs: string;
  /** Bytes. */
  used: number;
  total: number;
}

/** One reading of the machine that runs the vth server. Totals of all interfaces only; no address, no connection. */
export interface SystemSample {
  /** UTC ISO time of the reading. */
  at: string;
  cpu: { percent: number; /** One percent per core. */ cores: number[] } | null;
  memory: { used: number; total: number; percent: number; swap_used: number | null; swap_total: number | null } | null;
  /** Real filesystems only: no `/proc`, `/sys`, tmpfs. Null when the metric was not read. */
  disk: SystemDisk[] | null;
  /** Bytes per second; null in the first sample. */
  network: { rx_bytes_per_s: number | null; tx_bytes_per_s: number | null } | null;
  /** The vth server process only; no other process is ever listed. */
  process: { pid: number; cpu_percent: number | null; rss: number | null; threads: number | null; uptime_s: number | null } | null;
}

/** What the tab holds about the machine. `unavailable`: the server cannot import `psutil` (the host answers
 * `UNAVAILABLE` and the plugin says so). */
export interface SystemData {
  availability: { state: "ok" } | { state: "unavailable"; message: string };
  /** Null until the first event arrives. */
  sample: SystemSample | null;
  /** The host stops events while the tab is hidden: the numbers are the last ones. */
  paused: boolean;
}

// ---- usage-cost: `vth.usage.summary` and `vth.usage.subscribe` ----

export const USAGE_GROUPS = ["day", "model", "harness"] as const;
export type UsageGroup = (typeof USAGE_GROUPS)[number];

/** One row of `vth.usage.summary`: token and cost columns of the stored turns, grouped. Never message text, a session
 * title or an id: `key` is a day (`2026-12-06`), a model or a harness.
 * GAP (PLG-05, vth#782): the plan's row has `cost_known` but not how many of its turns have no cost, so a row that
 * mixes known and unknown turns cannot say "3 turns unknown". This design adds `unknown_turns` (0 when `cost_known`)
 * and defines `cost_usd` as the sum of the turns whose cost is known, null when none is. */
export interface UsageRow {
  key: string;
  turns: number;
  input_tokens: number | null;
  output_tokens: number | null;
  cache_tokens: number | null;
  cost_usd: number | null;
  cost_known: boolean;
  unknown_turns: number;
}

export interface UsageSummary {
  rows: UsageRow[];
  /** Counts the stored turns: a new turn makes a new revision. */
  revision: number;
}

export interface UsageData {
  /** The same turns, grouped three ways; `day` holds the last 30 days or more (at most 400 rows). */
  by: Record<UsageGroup, UsageSummary>;
  /** The gateway cannot read the chat store. */
  unavailable: string | null;
}

// ---- market-board: `vth.market.*` (host API 1) ----

export type BoardFeed = "stream" | "polled";

export interface BoardDataset {
  /** The dataset's id. */
  name: string;
  feed: BoardFeed;
  /** UTC ISO time of its last tick or poll. */
  updated_at: string;
}

/** One symbol of a dataset on the board. A figure the feed has not sent is null: shown as "unknown".
 * GAP (PLG-05, vth#782): answer 4 names `vth.market.subscribe` but answer 3 and the plan's host API 1 define only
 * `vth.market.history`: no call lists datasets or symbols, and none gives a quote. This design assumes the host
 * answers one row per symbol with `last`, `change` (a fraction against the previous close), `volume` and the last
 * closes for the sparkline, and one record per dataset with its feed kind and last update. */
export interface BoardRow {
  dataset: string;
  symbol: string;
  last: number | null;
  /** A fraction: 0.006 is +0.6 %. */
  change: number | null;
  volume: number | null;
  /** The last closes, oldest first. */
  spark: number[];
}

export interface BoardData {
  datasets: BoardDataset[];
  rows: BoardRow[];
  /** `down`: the stream of the streaming datasets is not sending. */
  connection: "live" | "down";
  /** UTC ISO time the stream stopped; null while live. */
  down_since: string | null;
}

// ---- crypto-movers: Binance's `!miniTicker@arr` ----

/** A spot USDT pair of the mini-ticker array. */
export interface MoverPair {
  symbol: string;
  price: number;
  /** A fraction against the price 24 h ago. */
  change: number;
  /** 24 h traded value in USDT. */
  quote_volume: number;
}

export interface MoversData {
  /** `connecting`: the websocket is not open yet. `open`: it is; `pairs` may still be empty. */
  stream: "connecting" | "open";
  pairs: MoverPair[];
  /** UTC ISO time of the last message; null before any. */
  updated_at: string | null;
}

// ---- the tab ----

export type EssentialData =
  | { kind: "system-monitor"; system: SystemData }
  | { kind: "usage-cost"; usage: UsageData }
  | { kind: "market-board"; board: BoardData }
  | { kind: "crypto-movers"; movers: MoversData };

/** What the tab loads for one of the four. `plugin` is null when it is not installed. */
export interface EssentialTab {
  plugin: JsPlugin | null;
  run: JsPluginRun;
  /** Null when `plugin` is null or broken. */
  data: EssentialData | null;
}

/** What the plugin asks its subscription for: `interval_ms` of `vth.system.subscribe`. */
export interface EssentialSubscription {
  interval_ms: number;
}

export interface EssentialTabApi {
  /** Opens a plugin by id: the host reads it, starts the frame, asks for the first data. */
  open(id: string, signal?: AbortSignal): Promise<EssentialTab>;
  /** `vth.system.subscribe`, `vth.usage.subscribe`, `vth.market.subscribe` or the plugin's own socket: the new data of
   * the plugin, each time the host or the stream sends. Returns the call that stops it. */
  subscribe(id: string, options: EssentialSubscription, onData: (data: EssentialData) => void): () => void;
}
