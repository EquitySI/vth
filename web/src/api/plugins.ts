/** The plugin catalog and the one-click change API (Spec 41 sections 15 to 17, docs/api/plugins-changes.md).
 *
 *  The page reads the catalog (`GET /api/v1/plugins/catalog?kind=all`, or one kind for a place that installs in place), what this machine offers by click
 *  (`GET /api/v1/plugins/changes`) and the README of one version of an item (`GET /api/v1/plugins/entry?id=&version=`). A change is two
 *  calls: `prepare` shows and keeps the plan, `apply` runs exactly that plan, and the page calls `apply` only from the
 *  confirm button of its review. Every call, read or change, sends `X-Requested-By: vth-ui`, and a change call JSON:
 *  a browser sends no `Sec-Fetch-Site` to a plain-http page on a LAN address or name, and the server's read rule lets
 *  a read of `/api/` through there only with that header (docs/server_access.md). The session cookie the
 *  first `prepare` sets is sent back by the browser, and the `confirm_id` lives only in the page's memory. A Python
 *  package, a profile or a dataset changes only from a page paired by the code the server shows on its terminal
 *  (`session/pair`, `session/confirm`); the page sends the typed code once and keeps none of it. Nothing here
 *  reaches another origin: every path is this server's.
 *
 *  The desktop app has no REST API: there every read runs as a read-only `plugins` command (`plugins-desktop.ts`) and
 *  every change call is refused before it reaches anything, as `plugins offers` tells the page. */
import { ApiError, type ErrorView } from "../design/contract/common";
import { CATALOG_KINDS as KINDS, knownKind, type CatalogKind as PluginKind } from "../design/contract/communityCatalog";
import { tierOf } from "../design/contract/pluginIds";
import { ApiError as CliError, run } from "./cli";
import type { ProfileRow } from "../design/contract/profiles";
import { profilesList, rowOf, type ProfileSource } from "./profiles";
import { isDesktop } from "./desktop";
import * as desktop from "./plugins-desktop";

/** The catalog kind of an entry under its version 1 name (`kind` of the listing): the change API reads it. */
export type CatalogKind = "js" | "source" | "execution" | "connector" | "profile" | "dataset" | "harness" | "execution-profile";

export const CATALOG_KINDS: readonly CatalogKind[] = ["js", "source", "execution", "connector", "profile", "dataset", "harness", "execution-profile"];

/** The plugin kinds (`plugin_kind` of the listing, Spec 41 CCR-41-16): every page shows these. */
export type { PluginKind };

export const PLUGIN_KINDS: readonly PluginKind[] = KINDS;

/** The plugin kind a catalog kind is: `js` is `page`, `source` is `dataset`; the others keep their name. */
export const pluginKindOfCatalog = (kind: CatalogKind | PluginKind): PluginKind => (kind === "js" ? "page" : kind === "source" ? "dataset" : kind);

/** An entry's plugin kind: the server's `plugin_kind`, else the one its catalog kind maps to. */
export const pluginKindOf = (item: Pick<CatalogItem, "kind"> & { plugin_kind?: PluginKind | undefined }): PluginKind =>
  item.plugin_kind ?? pluginKindOfCatalog(item.kind);

/** The same, or null when the server lists a kind that this page does not know: the entry is shown and never changed. */
export const knownKindOf = (item: Parameters<typeof pluginKindOf>[0]): PluginKind | null => knownKind(pluginKindOf(item));

/** Official exactly when the owner is `equitysi` (the server derives it from the owner, never from the author). */
export type CatalogTier = "official" | "community";

/** One released version: a copy kind has a `folder`, a package a `commit`, a built-in profile its `built_in` market id. */
export interface CatalogVersion {
  version: string;
  yanked: boolean;
  folder: string | null;
  commit: string | null;
  built_in: string | null;
  /** A JS plugin: this version is in the plugin folder (a roll back to it downloads nothing). */
  installed: boolean;
  /** When the repository's `releases.json` says this version came out (UTC), or null (CCR-41-32). A server before it
   * leaves it out. */
  released_at?: string | null | undefined;
}

/** One item of `vt.plugins.catalog.v1`: the catalog line, its entry fields and what this machine has of it. */
export interface CatalogItem {
  /** `<owner>/<name>` (plugin, profile, dataset) or `<owner>.<slug>` (package). */
  id: string;
  owner: string;
  tier: CatalogTier;
  name: string;
  title: string;
  /** The catalog kind under its version 1 name. */
  kind: CatalogKind;
  /** One of the plugin kinds: `js` is `page`, `source` is `dataset`. A later vth may name one that this page does not know. */
  plugin_kind: PluginKind;
  summary: string;
  tags: string[];
  license: string | null;
  support_url: string | null;
  hosts: string[];
  permissions: string[];
  /** The cover, served by the core's asset route only. */
  cover: { url: string; alt: string } | null;
  source: string;
  /** The repository the item lives in (the by-hand line of a package names it). */
  repo_url: string;
  /** A package: its folder in the repository. */
  folder: string | null;
  /** Always empty: no package installs from a prebuilt wheel. */
  wheels: { platform: string; file: string }[];
  latest: string;
  /** Oldest first, as the catalog lists them. */
  versions: CatalogVersion[];
  installed: boolean;
  current: string | null;
  pinned: boolean;
  update_available: boolean;
  /** What installing it adds to its place's list (a dataset, profile or venue id), or null (CCR-41-14). */
  adds?: string | null | undefined;
  /** An icon name: the installed JS plugin's own, else its kind's. */
  icon?: string | undefined;
  /** A package that changed on disk after the server started: it loads after a restart. */
  restart_pending?: boolean | undefined;
  /** It came with the desktop app (`included` of `vth plugins list`, from the app's bundle record): the page adds it. */
  included?: boolean | undefined;
  /** How an installed package came here (CCR-41-15); null for any other entry. */
  installed_from?: { kind: "git"; url: string; commit: string | null; folder: string | null } | { kind: "folder"; path: string; editable: boolean } | { kind: "other"; url: string } | null | undefined;
}

/** `vt.plugins.catalog.v1`: the same document whether the repository's catalog index is version 1 or 2. */
export interface CatalogListing {
  schema: "vt.plugins.catalog.v1";
  kind: string;
  revision: string;
  checked_at: string;
  changes: string;
  /** `as of <time>, offline` when the catalog is the last good copy of a failed read. */
  reason: string | null;
  /** How many lines of the catalog this vth left out, because their kind is of a later vth (CCR-41-37); an older server has
   *  no such field. */
  left_out?: number | undefined;
  entries: CatalogItem[];
}

/** What a kind offers by click on this machine. `pair`: a package, profile or dataset changes by click once the page
 * is paired by a terminal code (CCR-41-11). */
export interface KindOffer {
  changes: "click" | "pair" | "terminal" | "by_hand" | "none";
  reason: string | null;
  message: string | null;
}

/** The calling page's pairing (`ui_session`): `expires_at` is when its 15 minutes end. */
export interface UiSession {
  paired: boolean;
  expires_at: string | null;
  /** This server can show a code on its terminal. */
  can_pair: boolean;
}

/** `vt.plugins.changes.v1` */
export interface ChangeOffers {
  schema: "vt.plugins.changes.v1";
  /** False for a page that is not the one on this machine: it shows no change control. */
  local: boolean;
  install_mode: string;
  git: string | null;
  /** An execution profile is one file, as a market profile is: a server that gives it no offer of its own changes both alike. */
  kinds: { js: KindOffer; python: KindOffer; profile: KindOffer; dataset: KindOffer; "execution-profile"?: KindOffer | undefined };
  ui_session: UiSession;
  confirm_seconds: number;
}

/** A picture that a README names: `assets/<file>`, and its address of the asset route. */
export interface EntryPicture {
  file: string;
  url: string;
}

/** What is known of the README of a version: `ready`, `missing` (the release has none) or `offline` (the host does not
 *  answer and this PC has no copy). `version` is that of the text, `cut` says there was more of it, and `pictures` are the
 *  files it may show. `from` is `installed` for the copy kept when the version was installed. */
export interface EntryReadme {
  state: "ready" | "missing" | "offline";
  from: "release" | "branch" | "installed" | null;
  version: string | null;
  commit: string | null;
  cut: boolean;
  pictures: EntryPicture[];
}

/** What a version needs, from its own manifest. A field that the manifest of its kind does not have is empty. */
export interface EntryNeeds {
  hosts: string[];
  permissions: string[];
  credentials: string[];
  /** The author's sentence of what is sent. */
  sends: string;
}

/** One download of a dataset recipe: its `symbols`, or the `group` that its source lists when the recipe runs. */
export interface RecipeRequest {
  source: string;
  market: string;
  interval: string;
  symbols: string[];
  group: string | null;
  start: string;
}

/** What a dataset recipe downloads, the hosts it reaches and the limits of a recipe. */
export interface EntryRecipe {
  requests: RecipeRequest[];
  hosts: string[];
  limits: { requests: number; symbols: number };
}

/** One rule of an execution profile, in the words of the server. `hard` is never broken, `aim` is what is tried. */
export interface ExecutionRule {
  /** The field of the file, such as `timing.window`. */
  field: string;
  kind: "hard" | "aim";
  text: string;
}

/** The rules of an execution profile (`execution_profile`): the values of its file, and one row for each field. */
export interface EntryExecutionProfile {
  file: Readonly<Record<string, unknown>>;
  rules: ExecutionRule[];
}

/** `vt.plugins.entry.v1` of one version: the README without its front matter as `description` (markdown, drawn without
 *  HTML), the changelog as one text and as `changes` (a note per version, newest first), what the version `needs` (null when
 *  its manifest is not known), the `recipe` of a dataset recipe (null for any other kind, and when it is not known) and the images by the asset route. `readme` is null for an entry of a version 1 catalog, which has
 *  a description and no README. `source` and `revision` name the catalog copy the asset route serves its pictures from. */
export interface CatalogEntryText {
  id: string;
  source?: string | undefined;
  revision?: string | undefined;
  version?: string | undefined;
  commit?: string | null | undefined;
  readme?: EntryReadme | null | undefined;
  kind: CatalogKind;
  title: string;
  description: string | null;
  changelog: string | null;
  changes?: { version: string; text: string }[] | undefined;
  needs?: EntryNeeds | null | undefined;
  recipe?: EntryRecipe | null | undefined;
  /** The rules of an execution profile. Null for every other kind and when they cannot be read; a server that cannot read
   *  them at all has no such key, which says the same. */
  execution_profile?: EntryExecutionProfile | null | undefined;
  cover: { url: string; alt: string } | null;
  screenshots: { url: string; alt: string }[];
}

export type ChangeAction = "install" | "update" | "use" | "remove";

/** The kind a change names: `python` stands for every package kind. */
export type ChangeKind = "js" | "python" | "profile" | "dataset" | "execution-profile";

/** `changePrepareRequest`: there is no url, path or commit; `name` is the item's id. */
export interface ChangeRequest {
  kind: ChangeKind;
  action: ChangeAction;
  name: string;
  version?: string;
  allow_yanked?: boolean;
}

export type StoppedKind = "account" | "agent" | "alpha" | "bot" | "chat" | "connector" | "dataset" | "default" | "download" | "execution" | "follow" | "harness" | "market" | "profile" | "schedule" | "source" | "strategy" | "tab" | "unread";

/** One thing that a removal stops, by name: `market` is a market profile, `tab` a page's tab in the left bar. What this
 *  home uses of the plugin is named too (CCR-41-36): `download` is a dataset that came from it, `profile` a market
 *  profile that extends it, and `unread` a store that could not be checked. Of a chat harness, `agent` is a bot that chats
 *  with it, `chat` a chat by its title and `default` the harness of a new chat (CCR-41-37). */
export interface StoppedItem {
  kind: StoppedKind;
  name: string;
}

/** A file of the program of a chat harness that is read, below the person's home, and the fields of it. */
export interface HarnessFile {
  folder: string;
  file: string;
  fields: string[];
}

/** What a chat harness does on this PC, from its manifest: the programs it starts with the person's rights, the variables it
 *  sets for them, and the files of the program that it reads with the fields it reads there: its settings, and the file
 *  where the program keeps its own list of models (each left out when it is not read). */
export interface HarnessFacts {
  programs: string[];
  environment?: string[] | undefined;
  settings?: HarnessFile | null | undefined;
  models_file?: HarnessFile | null | undefined;
}

/** What a version asks for that the installed one does not. The lists after `credentials` and `sends` are of a chat harness:
 *  the programs it starts, the variables it sets, each file with its field (`~/.codex/config.toml: model`), and other words
 *  on what is sent, `old` null when they are not known (CCR-41-41). A list that is missing is one that an older server does
 *  not send, so nothing is known about it; an empty one says that nothing is new. */
export interface WidenedFacts {
  permissions: string[];
  hosts: string[];
  credentials?: string[];
  programs?: string[] | undefined;
  environment?: string[] | undefined;
  reads?: string[] | undefined;
  sends?: { old: string | null; new: string } | null | undefined;
}

/** `changeReview`: everything the person reads before the one button that applies it. */
export interface ChangeReview {
  kind: string;
  name: string;
  from_version: string | null;
  to_version: string | null;
  commit: string | null;
  source_url: string | null;
  /** A profile also has its `market_id`, `file`, the full `path` it is written to and the `text` that is written; a dataset
   *  its `recipe` and how many `symbols` it lists, null when a request names a group (CCR-41-33). */
  manifest: {
    permissions?: string[];
    connect?: string[];
    hosts?: string[];
    sends?: string;
    host_api?: number;
    credentials?: string[];
    market_id?: string;
    file?: string;
    path?: string;
    text?: string;
    recipe?: EntryRecipe;
    symbols?: number | null;
    harness?: HarnessFacts;
  } | null;
  widened: WidenedFacts | null;
  /** False when the manifest of the installed version is not known: `widened` then lists all that the new one asks for. */
  compared?: boolean | undefined;
  yanked: boolean;
  runs_code: boolean;
  files: number;
  size_bytes: number;
  /** A Python package: its pip name, the module it imports as and its manifest's contract revision (CCR-41-14). */
  distribution?: string | null | undefined;
  imports_as?: string | null | undefined;
  contract_revision?: number | null | undefined;
  /** The removal of a package: the accounts (`<connector>:<account>`) it makes unavailable, and why they are not known. */
  accounts?: string[] | undefined;
  accounts_error?: string | null | undefined;
  /** A removal: what stops working, by name (CCR-41-35). Empty when the server found nothing; an older one has no such field. */
  stops?: StoppedItem[] | undefined;
}

export interface ChangePrepared {
  confirm_id: string;
  expires_at: string;
  review: ChangeReview;
}

export type ChangeStage = "resolve" | "inspect" | "stage" | "check" | "install" | "verify";

/** `download` of `changeJob` (CCR-41-34): the counts of the download of a dataset. `symbol` is the one asked for now;
 *  `symbols` and `skipped` (those without data) are null until it ended, and `rows` is then that of the dataset. */
export interface JobDownload {
  requests_done: number | null;
  requests_total: number | null;
  rows: number;
  symbol: string | null;
  symbols: number | null;
  skipped: number | null;
}

/** `changeJob` (CCR-41-13): `percent` 0 to 100, the last lines of its log, and whether a cancel can still stop it:
 *  `open`, `requested` (it ends `cancelled` at its next stage) or `closed` (it ended, or it is installing). */
export interface ChangeJobState {
  state: "running" | "succeeded" | "failed" | "cancelled";
  stage: ChangeStage | null;
  percent?: number | null | undefined;
  log?: string[] | undefined;
  cancel?: "open" | "requested" | "closed" | undefined;
  /** Null for every change but the install or update of a dataset; an older server has no such field. */
  download?: JobDownload | null | undefined;
  result: unknown;
  error: string | null;
}

/** A refusal of the change API (`{code, reason, message}`) or another failed call, as the screens show errors. */
function refusalOf(status: number, body: unknown): ApiError {
  const doc = (body ?? {}) as { code?: unknown; reason?: unknown; message?: unknown; error?: { kind?: unknown; code?: unknown; message?: unknown } };
  const code = typeof doc.code === "string" ? doc.code : typeof doc.error?.kind === "string" ? doc.error.kind : typeof doc.error?.code === "string" ? doc.error.code : status >= 500 ? "UNAVAILABLE" : "INTERNAL";
  const message = typeof doc.message === "string" ? doc.message : typeof doc.error?.message === "string" ? doc.error.message : `the server answered ${status}`;
  const view: ErrorView = {
    code,
    message,
    problems: typeof doc.reason === "string" ? [{ field: "reason", message: doc.reason }] : [],
    retryable: status >= 500 || status === 429,
    command: null,
  };
  return new ApiError(view);
}

/** The reason word of a refusal (`confirm_expired`, `commit_moved`, ...), or null. */
export const reasonOf = (error: ErrorView): string | null => error.problems.find((problem) => problem.field === "reason")?.message ?? null;

/** The header of every call to `/api/`: what the server's read rule accepts where the browser sends no Fetch
 *  Metadata, and the word the change API needs (docs/api/plugins-changes.md, the guard). */
const READ_HEADERS = { "X-Requested-By": "vth-ui" } as const;

/** The headers of every change call: the CSRF word and JSON. */
const CHANGE_HEADERS = { ...READ_HEADERS, "Content-Type": "application/json" } as const;

/** One call of this server; a POST with `body` sends it as JSON. */
async function send(path: string, body: string | null, signal?: AbortSignal): Promise<Response> {
  const init: RequestInit = body === null ? { headers: READ_HEADERS } : { method: "POST", headers: CHANGE_HEADERS, body };
  try {
    return await fetch(path, { ...init, credentials: "same-origin", ...(signal ? { signal } : {}) });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError({ code: "NETWORK", message: "Cannot reach the PC.", problems: [], retryable: true, command: null });
  }
}

async function call<T>(path: string, body: string | null = null, signal?: AbortSignal): Promise<T> {
  const response = await send(path, body, signal);
  const answer: unknown = await response.json().catch(() => null);
  if (!response.ok) throw refusalOf(response.status, answer);
  return answer as T;
}

const post = <T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> => call<T>(path, JSON.stringify(body), signal);

/** Every item of the catalog, of every kind, next to what is installed. */
export const readCatalog = (signal?: AbortSignal): Promise<CatalogListing> =>
  isDesktop() ? desktop.desktopCatalog() : call<CatalogListing>("/api/v1/plugins/catalog?kind=all", null, signal);

/** The kinds a place lists: the plugin kinds, and `python` for every package kind. */
export type ListingKind = PluginKind | "python";

/** A refused command of the desktop app, as the screens show errors. */
const desktopError = (error: unknown, command: string): ApiError =>
  error instanceof CliError
    ? new ApiError({ code: error.kind, message: error.message, problems: [], retryable: error.kind === "NETWORK" || error.kind === "UNAVAILABLE", command })
    : new ApiError({ code: "NETWORK", message: "Cannot reach vth.", problems: [], retryable: true, command });

/** The items of one kind (`GET /api/v1/plugins/catalog?kind=`; `plugins catalog --kind` in the desktop app). */
export const readCatalogKind = (kind: ListingKind, signal?: AbortSignal): Promise<CatalogListing> =>
  isDesktop()
    ? run<CatalogListing>(["plugins", "catalog", "--kind", kind]).catch((error: unknown) => {
        throw desktopError(error, "plugins catalog");
      })
    : call<CatalogListing>(`/api/v1/plugins/catalog?kind=${encodeURIComponent(kind)}`, null, signal);

/** What this machine offers by click, per kind. */
export const readOffers = (signal?: AbortSignal): Promise<ChangeOffers> =>
  isDesktop() ? desktop.desktopOffers() : call<ChangeOffers>("/api/v1/plugins/changes", null, signal);

/** The README, the changelog and the pictures of one version of an item. */
export const readEntryText = (id: string, { version, signal }: { version: string; signal?: AbortSignal }): Promise<CatalogEntryText> =>
  isDesktop() ? desktop.desktopEntry(id, version) : call<CatalogEntryText>(`/api/v1/plugins/entry?id=${encodeURIComponent(id)}&version=${encodeURIComponent(version)}`, null, signal);

/** Reads the change and keeps its plan on the server; changes nothing. */
export const prepareChange = (request: ChangeRequest, signal?: AbortSignal): Promise<ChangePrepared> =>
  isDesktop() ? desktop.refuseChange() : post<ChangePrepared>("/api/v1/plugins/changes/prepare", request, signal);

/** Runs the plan of `confirm_id`. Only the confirm button of the review calls it. */
export const applyChange = (confirmId: string): Promise<{ job_id: string }> =>
  isDesktop() ? desktop.refuseChange() : post<{ job_id: string }>("/api/v1/plugins/changes/apply", { confirm_id: confirmId });

export const readJob = (jobId: string, signal?: AbortSignal): Promise<ChangeJobState> =>
  isDesktop() ? desktop.refuseChange() : call<ChangeJobState>(`/api/v1/plugins/changes/jobs/${encodeURIComponent(jobId)}`, null, signal);

/** Asks a running change to stop at its next stage. `BUSY` `too_late` once it is installing, `job_done` once it ended. */
export const cancelJob = (jobId: string): Promise<ChangeJobState> =>
  isDesktop() ? desktop.refuseChange() : post<ChangeJobState>(`/api/v1/plugins/changes/jobs/${encodeURIComponent(jobId)}/cancel`, {});

/** The media types the asset route serves: a `blob:` address of anything else (an SVG, a page) would be a document of
 *  this page's origin. */
const PICTURE_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

/** One picture of the asset route (`/api/v1/plugins/assets/...`), read with the header: an `<img>` cannot send it,
 *  so the page draws the bytes from a `blob:` address of its own. Only a PNG, JPEG or WebP comes back. */
export async function readAsset(url: string, signal?: AbortSignal): Promise<Blob> {
  if (isDesktop()) return desktop.desktopAsset(url, PICTURE_TYPES);
  const response = await send(url, null, signal);
  if (!response.ok) throw refusalOf(response.status, await response.json().catch(() => null));
  const type = (response.headers.get("content-type") ?? "").split(";")[0]!.trim().toLowerCase();
  if (!PICTURE_TYPES.has(type)) throw refusalOf(415, { message: `the asset route answered ${type || "no type"}, not a picture` });
  return new Blob([await response.arrayBuffer()], { type });
}

/** Keeps a plugin at a version (`version` null unpins). One click, no review. */
export const pinPlugin = (name: string, version: string | null, kind: ChangeKind = "js"): Promise<{ pinned: boolean; version: string | null }> =>
  isDesktop() ? desktop.refuseChange() : post("/api/v1/plugins/pin", { kind, name, version });

/** `session/pair`: the server writes a one-time code on the terminal that runs `vth serve`; the answer never holds
 * it. `UNAVAILABLE` `no_terminal` when the server cannot show one. */
export const pairSession = (): Promise<{ pairing: "terminal"; expires_at: string }> =>
  isDesktop() ? desktop.refuseChange() : post("/api/v1/plugins/session/pair", {});

/** `session/confirm`: the code the person typed. The answer sets a new, granted session cookie; the page keeps
 * nothing of the code. */
export const confirmSession = (code: string): Promise<UiSession & { paired: true }> =>
  isDesktop() ? desktop.refuseChange() : post("/api/v1/plugins/session/confirm", { code });

/** The profiles of this PC (`vth profiles list`): a catalog profile's detail shows the fields of its installed file. */
export const readProfiles = async (): Promise<(ProfileRow & ProfileSource)[]> => (await profilesList()).map(rowOf);

/** The calls of the Plugins page, one object so a test gives the screen fakes. */
export interface PluginsApi {
  catalog: typeof readCatalog;
  offers: typeof readOffers;
  entry: typeof readEntryText;
  prepare: typeof prepareChange;
  apply: typeof applyChange;
  job: typeof readJob;
  cancel: typeof cancelJob;
  pin: typeof pinPlugin;
  pair: typeof pairSession;
  confirm: typeof confirmSession;
  installedJs: () => Promise<JsPluginItem[]>;
  profiles: typeof readProfiles;
}

export const pluginsApi: PluginsApi = {
  catalog: readCatalog,
  offers: readOffers,
  entry: readEntryText,
  prepare: prepareChange,
  apply: applyChange,
  job: readJob,
  cancel: (jobId) => cancelJob(jobId),
  pin: pinPlugin,
  pair: pairSession,
  confirm: confirmSession,
  installedJs: () => listJsPlugins(),
  profiles: readProfiles,
};

// ---- JS plugins (Spec 41 section 8): the list, the install command and the two market reads of the host API ----

/** Where an item's files came from (`items[].source`); null for a folder put there by hand. */
export type JsItemSource =
  | { kind: "git"; url: string; commit: string | null; folder: string }
  | { kind: "folder"; path: string }
  | { kind: "catalog"; id: string; url: string; index_commit: string };

/** An item of `vt.plugins.js.list.v1` (Spec 41 section 9.3). */
export interface JsPluginItem {
  /** The plugin id `<owner>/<name>` (Spec 41 section 8.5, CCR-41-6): the page builds its addresses from it. */
  id: string;
  name: string;
  title: string;
  version: string;
  commit: string | null;
  source?: JsItemSource | null;
  /** Who stands behind its files, once the server says so (`installedTier`). */
  tier?: CatalogTier | null | undefined;
  entry: string;
  icon: string;
  host_api: number;
  permissions: string[];
  connect: string[];
  sends: string;
  status: "ok" | "broken";
  error: string | null;
}

/** The tier of an installed page: the server's, else official only for an `equitysi` id that came from the catalog. One
 * installed by hand is never official by its name alone. */
export const installedTier = ({ id, tier, source }: Pick<JsPluginItem, "id" | "tier" | "source">): CatalogTier =>
  tier ?? (source?.kind === "catalog" && tierOf(id) === "official" ? "official" : "community");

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
  changes: "terminal" | "by_hand" | "none";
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

export const listJsPluginsView = (): Promise<JsPluginsList> => (isDesktop() ? desktop.desktopJsList() : readJs<JsPluginsList>(""));

export const listJsPlugins = async (): Promise<JsPluginItem[]> => (await listJsPluginsView()).items;

/** `<owner>/<name>` as two path segments. */
const idPath = (id: string): string => id.split("/").map(encodeURIComponent).join("/");

/** A refused host read of the desktop app, as the host API names it. */
const hostError = (error: unknown): never => {
  if (error instanceof desktop.HostReadError) throw new JsPluginError(error.code, error.message);
  throw error;
};

export const jsDatasets = (id: string): Promise<JsDataset[]> =>
  isDesktop() ? desktop.desktopJsDatasets(id).catch(hostError) : readJs<JsDataset[]>(`/${idPath(id)}/datasets`);

export function jsHistory(id: string, query: JsHistoryQuery): Promise<JsHistory> {
  if (isDesktop()) return desktop.desktopJsHistory(id, query).catch(hostError);
  const params = new URLSearchParams({ dataset: query.dataset });
  if (query.symbols && query.symbols.length > 0) params.set("symbols", query.symbols.join(","));
  if (query.start) params.set("start", query.start);
  if (query.end) params.set("end", query.end);
  if (query.limit !== undefined) params.set("limit", String(query.limit));
  return readJs<JsHistory>(`/${idPath(id)}/history?${params.toString()}`);
}

/** The address a plugin's tab opens, `/plugins/<owner>/<name>`: the URL and its query are the view. */
export const jsPluginAddress = (id: string): string => `/plugins/${idPath(id)}`;

/** Where a plugin's files are served from, `/plugins-static/<owner>/<name>/<folder>/` (the folder is the commit, or
 *  `folder` for a plugin installed from a path). */
export const jsPluginBase = (item: Pick<JsPluginItem, "id" | "commit">): string =>
  `/plugins-static/${idPath(item.id)}/${encodeURIComponent(item.commit ?? "folder")}/`;

/** A plugin's file as text, read from where `jsPluginBase` says: over the server in a browser, by `plugins js-file` in the
 *  desktop app. */
export async function readPluginText(url: string): Promise<string> {
  if (isDesktop()) return desktop.desktopFileText(url);
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  return response.text();
}

/** A plugin's file as a `data:` address (an image of its page), read as `readPluginText` reads. */
export async function readPluginData(url: string): Promise<string> {
  if (isDesktop()) return desktop.desktopFileData(url);
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  const blob = await response.blob();
  return new Promise((done, fail) => {
    const reader = new FileReader();
    reader.onload = () => done(String(reader.result));
    reader.onerror = () => fail(new Error("a file could not be read"));
    reader.readAsDataURL(blob);
  });
}
