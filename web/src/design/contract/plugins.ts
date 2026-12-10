// The data of the Plugins screen (S-27, Spec 16 section 18.26, Spec 37 sections 2 and 3): the answer of
// `vth plugins list` (vt.plugins.list.v1). The screen only reads. The three changes (install, update,
// remove) run in a person's own terminal (D-101), so no call here changes anything.
//
// Mock addresses are written without their scheme, as in every area of this design.

/** The two rows of the catalog (Spec 37 section 2). */
export type PluginKind = "connectors" | "execution";

/** `ok` loads in a new process, `broken` is installed and does not load (then `error` is set). */
export type PluginStatus = "ok" | "broken" | "not_installed";

/** Where an installed package came from, from its `direct_url.json` (Spec 37 section 3); a user and password are
 * removed from every address. `null`: not installed, or installed from a package index. */
export type PluginSource =
  | { kind: "git"; url: string; commit: string }
  | { kind: "folder"; path: string; editable: boolean }
  | { kind: "other"; url: string }
  | null;

export interface PluginItem {
  /** The catalog name, the word the commands take: vector-trading-connectors. */
  name: string;
  kind: PluginKind;
  /** The entry point group the package registers in. */
  group: string;
  /** The importable package: vector_trading_connectors. */
  package: string;
  installed: boolean;
  /** Null when not installed. */
  version: string | null;
  source: PluginSource;
  status: PluginStatus;
  /** "<ExceptionClass>: <message>", cut to 500 characters, never a traceback. */
  error: string | null;
  /** Connectors: the sorted "<id>:<ENVIRONMENT>" keys of the connector classes it registers. Execution: the
   * sorted algorithm names it provides. */
  provides: string[];
  // GAP: no field says that a newer commit or version exists. `plugins list` reads local metadata only
  // (Spec 37 section 3: it sends nothing), so "update available" needs a command that asks the source (a
  // `plugins check`) or this field on the item. The screen shows it when it is set.
  latest?: string | null | undefined;
}

export interface PluginsView {
  /** `services.updater.detect_install_mode()`: `pip_wheel`, `editable_git` or `frozen_sidecar` today. Spec 16 section
   * 18.26 types it `string`: a mode a later build adds is shown, not refused. */
  install_mode: string;
  /** How a person changes plugins on this machine: "terminal" (Linux, macOS), "by_hand" (Windows: pip by
   * hand), "none" (the desktop app's bundled build). */
  changes: "terminal" | "by_hand" | "none";
  /** The program the copied commands start with: the absolute path of `vth` next to this Python, else "vth". */
  cli: string;
  /** One item per catalog row, in catalog order. */
  items: PluginItem[];
}

export interface PluginsApi {
  /** ["plugins", "list"]; read on load and on Refresh only, never polled (Spec 37 section 13). */
  list(signal?: AbortSignal): Promise<PluginsView>;
}
