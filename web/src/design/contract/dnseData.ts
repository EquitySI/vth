import type { BrokerAccount, BrokerEnvironment, BrokerQuote, BrokerSnapshot } from "./brokerRead";
import type { JsPlugin, JsPluginRun } from "./jsPlugins";

// What the host gives the three DNSE plugins of the owner `kimnt93` (PLG-25, addendum 2 answer 4): `dnse-data` and the
// market side of `dnse-dashboard` read core's `dnse` source through `vth.market.*` (host API 1); `dnse-account` and the
// account side of the dashboard read the broker through `vth.broker.*` (host API 3, in brokerRead.ts). The screens only
// read. A plugin of this owner is JS, has no host (`connect: []`) and sends nothing.
//
// What the source has (core's `dnse`): OHLCV history and realtime bars (anonymous MQTT) for stocks, indices and futures
// (`VN30F1M`, `VN30F2M`, `VN30F1Q`, `VN30F2Q`). Bid, ask and depth are NOT a dataset: the touch (best bid and ask with
// sizes) comes from `vth.broker.quote` and is "the order book" of v1. Full depth is not decided.
//
// GAP (PLG-25, vth#782): the market side has the GAPs of PLG-05's pluginData.ts: no call lists the datasets or says
// their coverage, and none says whether a feed is live. This design assumes the host answers one record per dataset
// (symbol, kind, first and last bar, bar count, feed) and one `as_of` time, which every age on the page is counted from.
// GAP (PLG-25, vth#782): the plan does not say where an index lives. This design assumes the DNSE indices (`VN30`) come
// with the stock market, so they are downloaded with `-m stock`.
// GAP (PLG-25, vth#782): the host's `market.history` has one interval per call. This design assumes the intervals
// 1m, 5m, 15m, 1h and 1D, each from the 1-minute bars the dataset holds.

/** The ids of the three plugins. The id is the owner and the name, as a plugin's address and row have it. */
export const DNSE_IDS = ["kimnt93/dnse-data", "kimnt93/dnse-account", "kimnt93/dnse-dashboard"] as const;
export type DnseId = (typeof DNSE_IDS)[number];

export function isDnseId(id: string): id is DnseId {
  return (DNSE_IDS as readonly string[]).includes(id);
}

export type DnseKind = "stock" | "index" | "future";
export const DNSE_KINDS: readonly DnseKind[] = ["stock", "index", "future"];

export const DNSE_INTERVALS = ["1m", "5m", "15m", "1h", "1D"] as const;
export type DnseInterval = (typeof DNSE_INTERVALS)[number];

/** `live`: the MQTT feed is sending. `polled`: read every few seconds by the host. `stale`: polled and not read for a
 * while. */
export type DnseFeed = "live" | "polled" | "stale";

export interface DnseDataset {
  symbol: string;
  kind: DnseKind;
  /** UTC ISO times of the first and the last 1-minute bar the dataset holds. */
  first_bar: string;
  last_bar: string;
  bars: number;
  feed: DnseFeed;
}

export interface DnseMarket {
  /** Empty: no `dnse` dataset is downloaded. */
  datasets: DnseDataset[];
  /** `down`: the feed is not sending; the last bars stay. */
  connection: "live" | "down";
  /** UTC ISO time the feed stopped; null while it is sending. */
  down_since: string | null;
  /** The exchange is trading, or is shut (the last bar is the day's last). */
  session: "open" | "closed";
  /** UTC ISO time of the host's reading: ages are counted from it. */
  as_of: string;
}

export interface DnseBar {
  /** UTC ISO time the bar opens. */
  t: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface DnseSeries {
  symbol: string;
  interval: DnseInterval;
  /** Oldest first. */
  bars: DnseBar[];
}

/** Why the account side shows what it shows. `unavailable`: the connector is down and the last snapshot stays, `age_s`
 * old. `paused`: the tab is hidden, so the host sent nothing. */
export type DnseHealth =
  | { state: "ok" }
  | { state: "unavailable"; message: string; age_s: number; retry_in_s: number }
  | { state: "paused" };

/** The account side of a tab. `accounts` is empty when no DNSE account is connected. */
export interface DnseAccount {
  accounts: BrokerAccount[];
  /** The snapshot of each account, by `account_id`. */
  snapshots: Record<string, BrokerSnapshot>;
  /** The touch of each watched symbol, by `account_id`; null where the connector cannot prove one. */
  quotes: Record<string, Record<string, BrokerQuote | null>>;
  /** The symbols whose touch the page reads. */
  watched: string[];
  health: DnseHealth;
  /** The plugin has no `broker.read`: the host answers PERMISSION and nothing is read. */
  blocked: boolean;
}

export type DnseData =
  | { kind: "dnse-data"; market: DnseMarket; series: DnseSeries | null }
  | { kind: "dnse-account"; account: DnseAccount }
  | {
      kind: "dnse-dashboard";
      market: DnseMarket;
      /** The front contract, the next one and the index: null where the dataset is not downloaded. */
      front: DnseSeries | null;
      next: DnseSeries | null;
      index: DnseSeries | null;
      account: DnseAccount;
    };

/** What the plugin's view asks the host for: the address's query. */
export interface DnseQuery {
  symbol: string;
  interval: DnseInterval;
  /** The kind chip of the explorer; null is every kind. */
  kind: DnseKind | null;
  /** An `account_id`; empty is the first account. */
  account: string;
}

export interface DnseOpen {
  /** Null when the plugin is not installed. */
  plugin: JsPlugin | null;
  run: JsPluginRun;
  /** Null when `plugin` is null or broken. */
  data: DnseData | null;
}

export interface DnseTabApi {
  /** Opens a plugin by id: the host reads it, starts the frame and answers the first reads for the view. */
  open(id: string, query: DnseQuery, signal?: AbortSignal): Promise<DnseOpen>;
  /** `vth.market.subscribe` and `vth.broker.subscribe`: the plugin's new data, each time the host sends. Returns the
   * call that stops it. */
  subscribe(id: string, query: DnseQuery, onData: (data: DnseData) => void): () => void;
}

/** The commands that bring a missing dataset: `vth data download -s dnse -m futures -i 1m`. */
export function downloadCommand(kind: DnseKind, cli = "vth"): string {
  return `${cli} data download -s dnse -m ${kind === "future" ? "futures" : "stock"} -i 1m`;
}

export const ENVIRONMENTS: readonly BrokerEnvironment[] = ["SANDBOX", "LIVE"];
