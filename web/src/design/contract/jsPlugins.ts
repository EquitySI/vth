// The data of the JS plugin screens (COM-07, vth#768; PLG-05): what an installed plugin is (a row of `js-list`), and
// what the host gives one plugin's frame. The list of plugins to install, update and remove, and the change itself,
// are in pluginCatalog.ts, which this file re-exports.
//
// Mock addresses are written without their scheme, as in every area of this design, except a plugin's
// `connect` origins, which are exactly what the manifest holds (`wss://host`, `https://host`).

/** What a plugin may ask the host for. `market.read` is host API 1; `system.read` and `usage.read` are host API 2
 * (PLG-05); `broker.read` is host API 3 (PLG-25, addendum 2 answer 4): a manifest with any of the three must have an
 * empty `connect`, so local and account data cannot leave the browser. */
export type JsPermission = "market.read" | "system.read" | "usage.read" | "broker.read";

/** `vth-plugin.json` of a plugin folder (schema `vth.plugin.v1`). */
export interface JsPluginManifest {
  schema: "vth.plugin.v1";
  /** `^[a-z0-9-]+$`: the word the commands and the address take. */
  name: string;
  /** What the sidebar and the title bar call it. */
  title: string;
  version: string;
  /** A relative path in the folder: the page the frame loads. */
  entry: string;
  /** A name of this design's icon set; the host falls back to a puzzle piece. */
  icon: string;
  /** 1: market data. 2: adds the local-data permissions and `vth.ui.setStatus` (PLG-05, the accepted plan answer 3).
   * 3: adds `broker.read`, the read-only view of a connected broker account (PLG-25, addendum 2 answer 4).
   * 4: adds `vth.view` and the `worker` runtime (PLG-49). */
  host_api: 1 | 2 | 3 | 4;
  /** PLG-49, from the accepted plan (issue 836): `iframe` is the default and today's plugin (an HTML page in a sandboxed
   * frame); `worker` runs one `.js` file in a Worker with no document and draws what it sends with `vth.view`
   * (src/contract/viewTree.ts). A worker needs host API 4 and an entry that ends in `.js`. */
  runtime?: "iframe" | "worker";
  permissions: JsPermission[];
  /** Exact `wss://host` or `https://host` origins, no wildcard, no path. The frame may connect to these and
   * to nothing else (the CSP `connect-src` of the plan). */
  connect: string[];
  /** One sentence: what the plugin sends, and to whom. */
  sends: string;
}

/** Where the files came from. `--url` + `--folder` (+ `--commit`), or `--path`. */
export type JsPluginSource =
  | { kind: "git"; url: string; folder: string }
  | { kind: "path"; path: string };

/** What the host checked in the folder before it copied anything. */
export interface JsPluginChecks {
  files: number;
  bytes: number;
  /** The host refuses a total over this many bytes (5 MB). */
  limit_bytes: number;
  /** Every file has one of the allowed extensions (.html .js .css .json .svg .png .woff2 .txt). */
  types_allowed: boolean;
  symlinks: number;
  submodules: number;
}

/** `ok`: the files and the manifest are in place. `broken`: installed, but the manifest or a file is gone or
 * unreadable (then `error` is set). */
export type JsPluginStatus = "ok" | "broken";

/** A row of `vth plugins js-list`: an installed plugin. */
export interface JsPlugin {
  /** `<owner>/<name>` (`equitysi/yahoo-chart`, `kimnt93/dnse-data`): what the sidebar, the address and the tab are keyed
   * by. GAP: the manifest holds the slug only (`name`), and the plan gives the id to the catalog and the path, so this
   * design assumes `js-list` reports the id of each installed plugin (its owner is the folder it was installed from). */
  id: string;
  manifest: JsPluginManifest;
  source: JsPluginSource;
  /** The exact commit that was installed; `--path` installs have none. */
  commit: string | null;
  /** UTC ISO time. */
  installed_at: string;
  checks: JsPluginChecks;
  status: JsPluginStatus;
  /** One line, cut to 500 characters, never a stack. */
  error: string | null;
}

export type {
  Availability,
  CatalogEntry,
  CatalogSource,
  CatalogVersion,
  ChangeAction,
  ChangeJob,
  ChangeRefusal,
  ChangeRequest,
  ChangeReview,
  PluginKindName,
  PluginsCatalogApi,
  PluginsCatalogView,
  Widened,
} from "./pluginCatalog";

// ---- one plugin's tab (`/plugins/<owner>/<name>?<query>`) ----

/** What the host knows about the frame of an open plugin.
 * - `loading`: the frame is loading the entry page and the host sent `hello`.
 * - `running`: the plugin answered `hello` and draws.
 * - `disconnected`: the plugin says its own connection (a websocket) is down; it retries with back-off.
 * - `blocked`: the frame tried to reach a host its manifest does not list; the sandbox stopped it.
 * - `crashed`: the plugin threw, or sent nothing for 30 s, or sent a message the host dropped. */
export type JsPluginRunState = "loading" | "running" | "disconnected" | "blocked" | "crashed";

export interface JsPluginRun {
  state: JsPluginRunState;
  /** UTC ISO time the state began. */
  since: string;
  /** `disconnected`: the origin that is down. `blocked`: the origin that was refused. */
  origin: string | null;
  /** `disconnected`: seconds until the plugin tries again. */
  retry_in_s: number | null;
  /** `disconnected`: how many tries so far. */
  attempts: number | null;
  /** `crashed`: the plugin's last error line, or why the host stopped it. */
  error: string | null;
  // GAP: the plan's host API has `vth.hello` and `vth.ui.setTitle` but no status report from the plugin and
  // no way for the host to know a websocket is down; `disconnected` assumes the plugin sends a status the
  // host shows (for example `vth.ui.setStatus`), `blocked` assumes the frame's `securitypolicyviolation` is
  // reported to the host, `crashed` is the host's own watchdog.
  // GAP: the Retry now button of `disconnected` assumes the host can tell the plugin to try again at once
  // (a message from the host to the frame; the plan's host API only has `hello` from the host). Reload needs
  // nothing: it only starts the frame again.
}

/** `vth.market.history` (host API v1): ISO-8601 UTC, columnar. */
export interface MarketHistory {
  datetime: string[];
  symbol: string[];
  open: number[];
  high: number[];
  low: number[];
  close: number[];
  volume: number[];
}

/** The query a plugin keeps in the address: the view. GAP: host API v1 has no `vth.ui.setQuery`, so a plugin
 * cannot write its own state into the address; this design assumes it can (a reload or a pasted address then
 * restores it, as the owner decided). */
export interface JsPluginQuery {
  symbol: string;
  range: "1D" | "5D" | "1M" | "6M" | "1Y";
}

/** What the tab loads. `plugin` is null when no plugin of that id is installed. */
export interface JsPluginTab {
  plugin: JsPlugin | null;
  run: JsPluginRun;
  /** The symbols the person typed into the plugin: the only thing that leaves, to the plugin's host. */
  symbols: string[];
  history: MarketHistory;
  /** The last live price the plugin drew, when it has any. */
  last: { t: number; price: number } | null;
}

export interface JsPluginTabApi {
  /** Opens a plugin by id with its query: the host reads the plugin, starts the frame, asks for history. */
  open(id: string, query: JsPluginQuery, signal?: AbortSignal): Promise<JsPluginTab>;
}
