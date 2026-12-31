// The data of the Plugins page (PLG-05, the accepted plan answers 1, 3, 4, 5 and the addendum): one catalog list per
// kind, read from the default repository of that kind (JS: vth-plugins, Python: vth-community), and a change that
// is two calls like the API's: `prepare` shows what the change does, `apply` runs it. There is no review feature,
// no pending repository and no place to add a source: the lists come from the two default repositories only.
//
// A field the accepted plan lacks is marked `GAP:` and raised in the PR text; nothing is invented silently.
// Mock addresses are written without their scheme, as in every area of this design.

import type { ErrorView, IsoTime } from "./common";
import type { JsPlugin, JsPermission } from "./jsPlugins";
import type { PluginSource } from "./plugins";
import type { BoardManifest } from "./marketplace";

/** The two groups a change names (`kind` of the change API): `js` is a page, `python` every package. The page shows
 * the five plugin kinds (`CatalogKind` in `communityCatalog.ts`), never these words. */
export type PluginKindName = "js" | "python";

/** The plugin kind of a Python package, and so the heading its row sits under: a connector, an execution algorithm or
 * a dataset source (`plugin_kind` of the listing, Spec 41 CCR-41-16). A page has none. */
export type PythonGroup = "connector" | "execution" | "dataset";

/** One version of a catalog entry, `vth.plugin.catalog.v1`: `{version, yanked, folder|commit}`. */
export interface CatalogVersion {
  version: string;
  /** Withdrawn by its author: not offered by default, and an install of it is chosen on purpose. */
  yanked: boolean;
  /** The exact 40-character commit this version is. GAP: the plan lists `folder|commit`; the change modal shows the
   * full commit for every version, so this design assumes every version has one (a JS folder has a commit too). */
  commit: string;
  /** JS: the folder of the plugin in the repository. Null for Python. */
  folder: string | null;
}

/** The health of what is installed, as the host reads it. `ok` loads, `broken` is installed and does not load (then
 * `error` is set). */
export type CatalogHealth = "ok" | "broken" | "not_installed";

/** A row of the catalog: the plan's catalog document plus what the host knows about this machine
 * (`installed`, `current`, `pinned`, `update_available`). */
export interface CatalogEntry {
  /** What a row, an address, a command and a mock store are keyed by: `<owner>/<name>` (JS), `<owner>.<slug>`
   * (Python), or the bare name of a built-in source of core (`binance`). The owner, the tier and the display come from
   * `contract/pluginIds.ts` and nowhere else; a row stores nothing that the id already says. */
  id: string;
  title: string;
  kind: PluginKindName;
  /** Python only: the heading of its row. GAP: see `PythonGroup`. */
  group: PythonGroup | null;
  /** One line of what it does, and a name of this design's icon set. GAP: the catalog document has no summary and
   * no icon; the row needs both, so this design assumes the entry carries them (a JS plugin's manifest has the icon). */
  summary: string;
  icon: string;
  /** Python only: the pip distribution name (`vector-trading-connectors`), the quiet second line of the row and the
   * `Distribution` fact of the review. GAP: the plan's catalog document names the package by its id; the distribution
   * and the import path below are what this design assumes the Python catalog also carries. Null for JS and built in. */
  distribution: string | null;
  /** Python only: the module the package imports as (`vth.community_kimnt93.ppo`; a legacy package keeps its own
   * module). Null for JS and built in. */
  imports_as: string | null;
  /** The newest version that is not yanked; empty for a built-in source (it has no version of its own). */
  latest: string;
  /** Newest first; empty for a built-in source. */
  versions: CatalogVersion[];
  /** Always false for a built-in source: `tierOf(id) === "built_in"` is a source of core, nothing is installed.
   * GAP: the plan says the page lists the built-in sources (`binance`, `yahoo`, `dnse`, `tradingview`, `synthetic`) and
   * the catalog document has none; this design assumes the page merges them into the Python list from core's own
   * registry, as rows with no version, no commit and no action. */
  installed: boolean;
  /** The installed version; null when not installed. */
  current: string | null;
  /** Kept at `current`: an update is offered but not taken until it is unpinned. GAP: the plan has `pin` for JS
   * plugins by the issue's text, not for Python packages; this design pins both. */
  pinned: boolean;
  /** `latest` is newer than `current`. */
  update_available: boolean;
  status: CatalogHealth;
  /** "<ExceptionClass>: <message>" or one line, cut to 500 characters, never a stack. */
  error: string | null;
  /** The installed copy came from this commit; null when not installed. */
  commit: string | null;
  /** JS: the installed plugin as `js-list` reads it (manifest, checks, installed time); the sidebar and the plugin's
   * own tab read it. GAP: the plan's catalog document does not carry the installed manifest; the page merges the
   * catalog with the host's own list. Null for Python and when not installed. */
  js: JsPlugin | null;
  /** Python: where the installed package came from, and what it registers (connectors as "<id>:<ENVIRONMENT>",
   * algorithms and data sources by name). */
  source: PluginSource;
  provides: string[];
}

/** Why a kind cannot change here, or that it can. The affected buttons are disabled with the reason, never hidden.
 * - `ok`: changes work.
 * - `bundle`: the desktop bundle; Python changes are not offered (`changes: "none"`); JS still works.
 * - `no_git`: JS plugins need `git` 2.43 or newer; `found` is what was found (null: no git at all).
 * - `by_hand`: Windows Python packages: pip by hand, no click.
 * - `forbidden`: this page is not the PC's own session (remote or paired): the list is read-only. */
export type Availability =
  | { state: "ok" }
  | { state: "bundle"; reason: string }
  | { state: "no_git"; found: string | null; needed: string }
  | { state: "by_hand" }
  | { state: "forbidden"; reason: string };

/** Where the list came from. */
export interface CatalogSource {
  /** The default repository of the kind, no scheme: github.com/EquitySI/vth-plugins. Never editable. */
  repo: string;
  /** The commit of the repository the list was read at (40 characters). */
  commit: string;
  /** When `Check for updates` last read the catalog; null when it never did on this machine. */
  checked_at: IsoTime | null;
}

export interface PluginsCatalogView {
  kind: PluginKindName;
  /** Catalog order; the Python ones are grouped by `group`. */
  entries: CatalogEntry[];
  availability: Availability;
  source: CatalogSource;
  /** The program the copied commands start with (`git --version`, `pip`). */
  cli: string;
  /** Python: how this vth was installed, for the by-hand text. Null for JS. */
  install_mode: "pip_wheel" | "editable_git" | "frozen_sidecar" | null;
}

// ---- a change ----

/** `use` is JS only: the version is in the plugin folder already, so choosing it downloads nothing. */
export type ChangeAction = "install" | "update" | "use" | "remove";

export interface ChangeRequest {
  kind: PluginKindName;
  action: ChangeAction;
  /** The plugin's `id`. */
  id: string;
  /** The version to install, update to or use; null for `remove`. */
  version: string | null;
  /** The person chose a yanked version on purpose. */
  allow_yanked?: boolean;
}

/** What an update adds, exactly. */
export interface Widened {
  permissions: JsPermission[];
  /** Exact `wss://host` or `https://host` origins. */
  hosts: string[];
  /** A chat harness: the programs it starts, the names of the variables it sets for them, each file that is read with its
   *  field (`~/.codex/config.toml: model`), and what it says is sent, when that says something else now. */
  programs?: string[] | undefined;
  environment?: string[] | undefined;
  reads?: string[] | undefined;
  sends?: { old: string | null; new: string } | null | undefined;
}

/** What the marketplace adds to a review. */
export interface MarketReviewPart {
  /** `binance_ohlcv_1m`, `kimnt93.dnse_ohlcv_1d`. */
  shown: string;
  /** `equitysi` or the author's username. */
  owner: string;
  /** "Data", "Board", "Plugin", "Execution". */
  kind_label: string;
  /** The board the entry adds, or null. */
  board: BoardManifest | null;
  /** Where the install shows up in the app, in words: "Its own tab in the left bar", "An item in Datasets". Null when
   * it adds nothing the person sees (an execution algorithm). */
  adds?: string | null | undefined;
}

/** The answer of `prepare`: everything the person reads before the one button that applies it. Nothing was changed. */
export interface ChangeReview {
  /** `apply` takes it. GAP: the plan has `confirm_id` for Python `install`; this design assumes JS and `remove` have
   * one too, and that it lives 120 seconds. */
  confirm_id: string;
  /** When the confirm id stops being good (120 s after `prepare`). */
  expires_at: IsoTime;
  kind: PluginKindName;
  action: ChangeAction;
  /** The plugin's `id`; the owner row of the review is `ownerOf(id)`. */
  id: string;
  title: string;
  /** Python: the pip distribution name and the import path (see `CatalogEntry`). Null for JS. */
  distribution: string | null;
  imports_as: string | null;
  /** The installed version before; null on an install. */
  from: string | null;
  /** The version after; null on a remove. */
  to: string | null;
  /** The full 40-character commit; null on a remove. */
  commit: string | null;
  /** The default repository, no scheme. */
  repo: string;
  /** The chosen version was withdrawn. */
  yanked: boolean;
  /** JS: how much will be copied. Null for Python. */
  files: number | null;
  bytes: number | null;
  /** JS: the host API of the manifest. */
  host_api: 1 | 2 | 3 | 4 | null;
  /** Python: the contract revision of the package. */
  contract_revision: number | null;
  /** What it may ask for; the hosts it connects to; what it says it sends. */
  permissions: JsPermission[];
  connect: string[];
  sends: string;
  /** Python: the credentials the code can read. */
  credentials: string[];
  /** The update asks for something that the installed version does not. */
  widened: Widened | null;
  /** Remove: what stops working. */
  stops: string[];
  /** Python: the change loads after a restart (Spec 37). */
  restart: boolean;
  /** The marketplace's own words (UX-06): the id as it is shown (an official id has no prefix, so `ownerOf` cannot tell
   * the owner), the owner, the kind's word and the board the entry adds. Absent on a change of the Plugins page. */
  market?: MarketReviewPart | undefined;
  /** GAP: the plan's `prepare` has no field for what a `use` or an `update` replaces; the modal shows `from` and `to`. */
}

export type ChangeStageId = "resolve" | "inspect" | "stage" | "check" | "install" | "verify";
export type ChangeStageState = "waiting" | "running" | "done" | "failed";

export interface ChangeStage {
  id: ChangeStageId;
  state: ChangeStageState;
}

/** A change that was applied: it walks its stages. JS: resolve, inspect, stage, install, verify. Python: resolve,
 * inspect, stage, check, install, verify. */
export interface ChangeJob {
  id: string;
  request: ChangeRequest;
  state: "running" | "succeeded" | "failed";
  /** The stage that runs, or the one that failed; null before the first. */
  stage: ChangeStageId | null;
  stages: ChangeStage[];
  /** Succeeded: what happened, in a sentence, and whether a restart loads it. */
  result: { message: string; restart: boolean } | null;
  /** Failed: the message and the problem as the host sent them, and what was left as it was. */
  error: ErrorView | null;
}

/** Why `apply` did nothing. `NO_WHEEL` (PLG-29, addendum 4): a native package has no prebuilt wheel for this platform; the
 * click and the CLI refuse, and only `vth plugins install --path <DIR>` can build it. GAP: the plan has `FORBIDDEN` for a page that is not the PC's own; `STALE_REVIEW` (the
 * commit moved since the review) and `EXPIRED` (the confirm id lived 120 s) are assumed codes of the same shape. */
export type ChangeRefusalCode = "FORBIDDEN" | "STALE_REVIEW" | "EXPIRED" | "NO_WHEEL";

export interface ChangeRefusal {
  code: ChangeRefusalCode;
  message: string;
  /** In words: only the PC's own page can change plugins; the commit moved since the review. */
  reason: string;
}

export interface PluginsCatalogApi {
  /** ["plugins", "catalog"] (the plugins of one kind: the list and what is installed). Without `check` it reads what
   * this machine knows (no call to the repository, so the page makes none on load); with `check` it reads the
   * repository now and sets `source.checked_at`. Never polled. GAP: the plan's `catalog` has no `check` switch. */
  catalog(kind: PluginKindName, options?: { check?: boolean }, signal?: AbortSignal): Promise<PluginsCatalogView>;
  /** Reads the change and what it does; changes nothing. */
  prepare(request: ChangeRequest, signal?: AbortSignal): Promise<ChangeReview>;
  /** Runs a prepared change. Rejects with a FORBIDDEN, STALE_REVIEW or EXPIRED error (`ChangeRefusal`) when it does nothing. */
  apply(confirm_id: string, signal?: AbortSignal): Promise<ChangeJob>;
  /** The state of a running change; the page asks again every second while it runs. */
  job(id: string, signal?: AbortSignal): Promise<ChangeJob>;
  /** Keeps a plugin at its version (or lets it update again). One click, no review. */
  pin(kind: PluginKindName, id: string, pinned: boolean, signal?: AbortSignal): Promise<CatalogEntry>;
}
