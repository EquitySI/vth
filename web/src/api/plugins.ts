/** The plugin packages (`vth plugins`, Spec 37, docs/cli/14_plugins.md).
 *
 *  The page only reads `plugins list`. A change runs only when a person types it on their own
 *  terminal, so this module builds that command as text and never runs it. Every value in the
 *  command passes a rule first: Spec 37's URL and commit rules (the same regexes as
 *  `services/plugin_sources.py`), and for a folder or the path of vth, printable ASCII without a
 *  character that any common shell reads inside single quotes. */
import type { PluginsApi, PluginsView } from "../design/contract/plugins";
import { run } from "./cli";
import { viewed } from "./settings";

export type PluginStatus = "ok" | "broken" | "not_installed";
export type PluginChanges = "terminal" | "by_hand" | "none";

export type PluginSource =
  | { kind: "git"; url: string; commit: string; folder?: string | null }
  | { kind: "folder"; path: string; editable: boolean }
  | { kind: "other"; url: string };

/** An item of `vt.plugins.list.v1`. The two catalog rows are `connectors` and `execution`; a community package
 *  installed with `--folder` has `kind: "source"` and `group: "vector_trading.sources"` (Spec 41 section 9.1). The
 *  type keeps the two kinds of the design's contract (`design/contract/plugins.ts`), so the page does not yet show a
 *  `source` row's kind. */
export interface PluginItem {
  name: string;
  kind: "connectors" | "execution";
  group: string;
  package: string;
  installed: boolean;
  version: string | null;
  source: PluginSource | null;
  status: PluginStatus;
  error: string | null;
  provides: string[];
}

/** `vt.plugins.list.v1` */
export interface PluginList {
  install_mode: string;
  changes: PluginChanges;
  cli: string;
  items: PluginItem[];
}

export const listPlugins = (): Promise<PluginList> => run<PluginList>(["plugins", "list"]);

// Spec 37 section 4, as `plugin_sources.py` has them (`_URL`, `_HOST_LABEL`, `_COMMIT`,
// `_PATH_SPECIAL`, the 2048 limit and the segment rule).
export const URL_RULE = /^https:\/\/[A-Za-z0-9.-]+(:[0-9]{1,5})?(\/[A-Za-z0-9._~-]+)+\/?$/;
export const HOST_LABEL_RULE = /^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?$/;
export const COMMIT_RULE = /^[0-9a-f]{40}$/;
export const PATH_SPECIAL = /[;\[\]#@\x00-\x1f\x7f]/;
const URL_LIMIT = 2048;

/** Printable ASCII but `'` (ends the quote), `\` (an escape inside fish's single quotes) and `!`
 *  (csh history, even inside single quotes). No control, bidi, zero-width or look-alike
 *  character can pass, so the command reads exactly as it runs. */
const SHELL_SAFE = /^[\x20\x22-\x26\x28-\x5b\x5d-\x7e]+$/;
const PATH_LIMIT = 4096;
const NAME_RULE = /^[a-z0-9]+(-[a-z0-9]+)*$/;

/** A catalog name, the word `vth plugins` commands take. */
export const checkName = (name: string): boolean => NAME_RULE.test(name);

/** The URL as `vth plugins install` takes it (a trailing `/` dropped), or null when Spec 37
 *  refuses it. */
export function checkUrl(url: string): string | null {
  if (url.length > URL_LIMIT || !URL_RULE.test(url)) return null;
  const cleaned = url.endsWith("/") ? url.slice(0, -1) : url;
  const rest = cleaned.slice("https://".length);
  const slash = rest.indexOf("/");
  const host = rest.slice(0, slash).split(":")[0]!;
  const path = rest.slice(slash + 1);
  if (!host.split(".").every((label) => HOST_LABEL_RULE.test(label))) return null;
  if (path.split("/").some((segment) => segment === "" || segment === "." || segment === "..")) return null;
  return cleaned;
}

export const checkCommit = (commit: string): string | null => (COMMIT_RULE.test(commit) ? commit : null);

/** An absolute folder without `.`, `..` or empty segments (a trailing `/` dropped), which
 *  `plugin_sources._check_folder` takes unchanged; null for anything else. */
export function checkFolder(path: string): string | null {
  if (path.length > PATH_LIMIT || !path.startsWith("/") || !SHELL_SAFE.test(path) || PATH_SPECIAL.test(path)) return null;
  const cleaned = path.length > 1 && path.endsWith("/") ? path.slice(0, -1) : path;
  if (cleaned === "/") return cleaned;
  if (cleaned.slice(1).split("/").some((segment) => segment === "" || segment === "." || segment === "..")) return null;
  return cleaned;
}

/** `vth`, or an absolute path ending in `/vth` (Spec 37 section 3, `cli` on POSIX). */
export function checkCli(cli: string): string | null {
  if (cli === "vth") return cli;
  return cli.length <= PATH_LIMIT && cli.startsWith("/") && cli.endsWith("/vth") && SHELL_SAFE.test(cli) ? cli : null;
}

export type PluginAction = "install" | "update" | "remove";

/** What a command takes besides the name: install needs a URL (with an optional commit) or a
 *  folder; update takes an optional commit; remove takes nothing. */
export type CommandSource =
  | { url: string; commit?: string }
  | { path: string }
  | { commit?: string }
  | null;

const quote = (value: string) => `'${value}'`;

/** The command a person copies into a terminal, every value single-quoted, or null when any value
 *  fails its rule or the source does not fit the action. */
export function pluginCommand(cli: string, action: PluginAction, name: string, source: CommandSource): string | null {
  const program = checkCli(cli);
  if (program === null || !NAME_RULE.test(name)) return null;
  const words = [quote(program), "plugins", action, quote(name)];
  const commit = source !== null && "commit" in source && source.commit !== undefined && source.commit !== "" ? source.commit : null;
  if (commit !== null && checkCommit(commit) === null) return null;
  if (action === "install") {
    if (source !== null && "url" in source) {
      const url = checkUrl(source.url);
      if (url === null) return null;
      words.push("--url", quote(url));
    } else if (source !== null && "path" in source) {
      const path = checkFolder(source.path);
      if (path === null || commit !== null) return null;
      words.push("--path", quote(path));
    } else {
      return null;
    }
  } else if (action === "update") {
    if (source !== null && ("url" in source || "path" in source)) return null;
  } else if (source !== null) {
    return null;
  }
  if (commit !== null) words.push("--commit", quote(commit));
  return words.join(" ");
}

/** The call of the Plugins screen: `plugins list` only (Spec 37 section 13: on load and on Refresh, never polled). The
 * page runs no change; a command is copied as text. A command cannot be cancelled, so the screen's abort signal only
 * stops it using the answer. */
export const pluginsApi: PluginsApi = {
  list: () => viewed(async () => (await listPlugins()) as PluginsView, "plugins list"),
};

// ---- JS plugins (Spec 41 section 8): the list, the install command and the two market reads of the host API ----

/** Where an item's files came from (`items[].source`); null for a folder put there by hand. */
export type JsItemSource =
  | { kind: "git"; url: string; commit: string | null; folder: string }
  | { kind: "folder"; path: string };

/** An item of `vt.plugins.js.list.v1` (Spec 41 section 9.3). */
export interface JsPluginItem {
  /** The plugin id `<owner>/<name>` (Spec 41 section 8.5, CCR-41-6): the page builds its addresses from it. */
  id: string;
  name: string;
  title: string;
  version: string;
  commit: string | null;
  source?: JsItemSource | null;
  entry: string;
  icon: string;
  host_api: number;
  permissions: string[];
  connect: string[];
  sends: string;
  status: "ok" | "broken";
  error: string | null;
}

/** `vth-plugin.json` (schema `vth.plugin.v1`). */
export interface JsPluginManifest {
  schema: "vth.plugin.v1";
  name: string;
  title: string;
  version: string;
  entry: string;
  icon: string;
  host_api: 1;
  permissions: string[];
  connect: string[];
  sends: string;
}

/** Where the files came from, as `installed` and `reviews` give it (the commit is a field of the row). */
export type JsPluginSource = { kind: "git"; url: string; folder: string } | { kind: "path"; path: string };

/** What the host counted before it copied anything (`js-install`, Spec 41 section 9.3). */
export interface JsPluginChecks {
  files: number;
  bytes: number;
  limit_bytes: number;
  types_allowed: boolean;
  symlinks: number;
  submodules: number;
}

/** An installed plugin of `installed`: the same plugins as `items`, with the manifest and the install checks. */
export interface JsPlugin {
  manifest: JsPluginManifest;
  source: JsPluginSource;
  commit: string | null;
  installed_at: string;
  checks: JsPluginChecks;
  status: "ok" | "broken";
  error: string | null;
}

/** A `js-install --dry-run` kept for a decision: cloned and checked, NOT installed. `commit` is "" for a path. */
export interface JsPluginReview {
  manifest: JsPluginManifest;
  source: JsPluginSource;
  commit: string;
  staged_at: string;
  checks: JsPluginChecks;
  problems: string[];
  installed_version: string | null;
}

/** The document of `vth plugins js-list` and `GET /api/v1/plugins-js` (`vt.plugins.js.list.v1`). */
export interface JsPluginsList {
  schema?: "vt.plugins.js.list.v1";
  changes: PluginChanges;
  cli: string;
  items: JsPluginItem[];
  installed: JsPlugin[];
  reviews: JsPluginReview[];
}

export interface JsDataset {
  id: string;
  source: string;
  market: string;
  interval: string;
  symbols: string[];
}

/** Columnar bars of `market.history`. */
export interface JsHistory {
  datetime: string[];
  symbol: string[];
  open: number[];
  high: number[];
  low: number[];
  close: number[];
  volume: number[];
}

export interface JsHistoryQuery {
  dataset: string;
  symbols?: string[] | undefined;
  start?: string | undefined;
  end?: string | undefined;
  limit?: number | undefined;
}

/** A refused read: `code` is one of the codes of the host API (`PERMISSION`, `NOT_FOUND`, `INVALID`, ...). */
export class JsPluginError extends Error {
  constructor(
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

async function readJs<T>(path: string): Promise<T> {
  const response = await fetch(`/api/v1/plugins-js${path}`, { headers: { "X-Requested-By": "vth-web" } });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (body as { error?: { kind?: string; message?: string } } | null)?.error;
    throw new JsPluginError(error?.kind ?? "INTERNAL", error?.message ?? `the server failed (${response.status})`);
  }
  return body as T;
}

export const listJsPluginsView = (): Promise<JsPluginsList> => readJs<JsPluginsList>("");

export const listJsPlugins = async (): Promise<JsPluginItem[]> => (await listJsPluginsView()).items;

/** `<owner>/<name>` as two path segments. */
const idPath = (id: string): string => id.split("/").map(encodeURIComponent).join("/");

export const jsDatasets = (id: string): Promise<JsDataset[]> => readJs<JsDataset[]>(`/${idPath(id)}/datasets`);

export function jsHistory(id: string, query: JsHistoryQuery): Promise<JsHistory> {
  const params = new URLSearchParams({ dataset: query.dataset });
  if (query.symbols && query.symbols.length > 0) params.set("symbols", query.symbols.join(","));
  if (query.start) params.set("start", query.start);
  if (query.end) params.set("end", query.end);
  if (query.limit !== undefined) params.set("limit", String(query.limit));
  return readJs<JsHistory>(`/${idPath(id)}/history?${params.toString()}`);
}

/** The folder of the repository a plugin lives in: a name of the same rule as the plugin's. */
const FOLDER_RULE = /^[A-Za-z0-9._-]+(\/[A-Za-z0-9._-]+)*$/;

/** The command to copy for `vth plugins js-install` (Spec 41 section 8.2), every value single-quoted; null when a
 *  value fails its rule. The page never runs it: a JS plugin is installed on a terminal. */
export function jsInstallCommand(name: string, url: string, folder: string, commit: string): string | null {
  const cleanUrl = checkUrl(url);
  if (!checkName(name) || cleanUrl === null) return null;
  const words = [quote("vth"), "plugins", "js-install", quote(name), "--url", quote(cleanUrl)];
  const where = folder === "" ? name : folder;
  if (!FOLDER_RULE.test(where) || where.split("/").some((part) => part === "." || part === "..")) return null;
  words.push("--folder", quote(where));
  if (commit !== "") {
    if (checkCommit(commit) === null) return null;
    words.push("--commit", quote(commit));
  }
  return words.join(" ");
}

/** The address a plugin's tab opens, `/plugins/<owner>/<name>`: the URL and its query are the view. */
export const jsPluginAddress = (id: string): string => `/plugins/${idPath(id)}`;

/** Where a plugin's files are served from, `/plugins-static/<owner>/<name>/<folder>/` (the folder is the commit, or
 *  `folder` for a plugin installed from a path). */
export const jsPluginBase = (item: Pick<JsPluginItem, "id" | "commit">): string =>
  `/plugins-static/${idPath(item.id)}/${encodeURIComponent(item.commit ?? "folder")}/`;
