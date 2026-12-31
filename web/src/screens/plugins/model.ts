import { knownKindOf, PLUGIN_KINDS, pluginKindOf, pluginKindOfCatalog, type CatalogItem, type CatalogKind, type CatalogTier, type CatalogVersion, type ChangeAction, type ChangeOffers, type KindOffer, type PluginKind } from "../../api/plugins";
import { displayId } from "../../design/contract/pluginIds";

export { KIND_ICON, KIND_LABEL } from "../../design/contract/communityCatalog";

export { displayId, ownerOf, slugOf } from "../../design/contract/pluginIds";

// What the Plugins page does with the catalog (PLG-15, PLG-29 design): the id as a person reads it, the kind's family
// and chip, what this machine offers per kind, how a row stands, which versions the menu offers and what each one does,
// and the command line under an item. Pure functions of the catalog and of `GET /api/v1/plugins/changes`.

/** The owner of the official items: the lower-cased login of the EquitySI organisation. */
export const OFFICIAL_OWNER = "equitysi";

/** The groups the change API knows a catalog kind by (`kinds` of `plugins/changes`, `kind` of a change): `js` is a page,
 * `python` every package (a connector, a package dataset, an execution algorithm, a chat harness), and a market profile,
 * an execution profile and a dataset are their own. Never shown: the page shows the kinds. */
export type Family = "js" | "python" | "profile" | "dataset" | "execution-profile";

export function familyOf(kind: CatalogKind): Family {
  switch (kind) {
    case "js":
      return "js";
    case "profile":
      return "profile";
    case "dataset":
      return "dataset";
    case "execution-profile":
      return "execution-profile";
    default:
      return "python";
  }
}

/** Whether a change of the family is a file of settings: no code of the plugin runs, and nothing has to restart. */
export const isSettingsFile = (family: string): boolean => family === "profile" || family === "execution-profile";

/** The kinds the page shows, in chip order. */
export const KINDS: readonly PluginKind[] = PLUGIN_KINDS;

/** The kinds a filter offers for `items`, in chip order. An execution profile is offered once the server lists one (or the
 * address asks for it): a vth that does not know them has nothing to show under it. */
export const offeredKinds = (items: readonly Pick<CatalogItem, "kind" | "plugin_kind">[], asked: readonly PluginKind[] = []): PluginKind[] =>
  KINDS.filter((kind) => kind !== "execution-profile" || asked.includes(kind) || items.some((item) => pluginKindOf(item) === kind));

/** The name of a list that holds one kind. */
export const KIND_HEADING: Record<PluginKind, string> = {
  profile: "Market profiles",
  connector: "Connectors",
  dataset: "Datasets",
  execution: "Execution algorithms",
  "execution-profile": "Execution profiles",
  harness: "Chat harnesses",
  page: "Pages",
};

/** The key of the translation of `KIND_HEADING.page`: "Pages" is the key of the pages of a long list. */
export const PAGES_HEADING_KEY = "Pages (a kind of plugin)";

/** What the list says when nothing of its one kind is installed. */
export const NONE_INSTALLED: Record<PluginKind, string> = {
  profile: "No market profile is installed",
  connector: "No connector is installed",
  dataset: "No dataset is installed",
  execution: "No execution algorithm is installed",
  "execution-profile": "No execution profile is installed",
  harness: "No chat harness is installed",
  page: "No page is installed",
};

/** The kind an item or a catalog kind is shown as; one that this page does not know keeps its own id. */
export const shownKind = (of: CatalogKind | PluginKind | Pick<CatalogItem, "kind" | "plugin_kind">): PluginKind =>
  typeof of === "string" ? pluginKindOfCatalog(of) : pluginKindOf(of);

// ---- what is installed ----

/** One spelling for the two an id has: `owner/name`, and `owner.name` for a package. */
export const spelled = (id: string): string => id.replace("/", ".").toLowerCase();

/** A row of `vth plugins list`: a package (once per group of entry points), a profile or a dataset. */
export interface InstalledRow {
  name: string;
  installed: boolean;
  kind?: string | undefined;
  /** The entry point group of a package; null for a profile and a dataset. */
  group?: string | null | undefined;
  owner?: string | null | undefined;
  slug?: string | null | undefined;
  tier?: CatalogTier | null | undefined;
  version?: string | null | undefined;
  status?: string | undefined;
  error?: string | null | undefined;
  pinned?: boolean | undefined;
  included?: boolean | undefined;
  /** What it adds: the venues of a connector (`venue:environment`), the algorithms of an execution package, the source ids of
   * a dataset package, the market id of a profile. */
  provides?: string[] | undefined;
}

// ---- what this machine offers ----

/** How a kind changes here. `click`: the buttons and the review. `pair`: the same buttons, and the first click pairs
 * the page by a code the terminal shows (a package, a profile or a dataset). `command`: the command line only, with
 * the reason. `none`: this page is not the PC's own, so it shows no change control at all. */
export type Offer = { state: "click" } | { state: "pair" } | { state: "command"; reason: string } | { state: "none"; reason: string };

/** The buttons and the review work for this offer (after a pairing, for `pair`). */
export const isClickable = (offer: Offer): boolean => offer.state === "click" || offer.state === "pair";

/** Not this PC's own page: a phone, a tablet, another computer or a remote session. */
export const NOT_LOCAL = "This page is not the one on the PC that runs vth, so it cannot change plugins. Open Plugins on that PC.";

/** A package, a profile or a dataset when the server cannot show a pairing code (`no_terminal`): it runs in the
 * background, under another program, in the desktop app or on Windows. */
export const NO_TERMINAL =
  "vth serve does not run in the foreground of a terminal, so it cannot show a pairing code: run this command in a terminal on this PC.";

/** Why the desktop app offers no click change (`plugins offers`): a command it runs cannot be told from another program's,
 *  and it has no terminal to show a pairing code on. */
export const DESKTOP_APP = "The desktop app changes no plugin: run this command in a terminal on this PC.";

function gitReason(offers: ChangeOffers): string {
  return offers.git === null
    ? "Page plugins need git 2.43 or newer, and no git was found on this PC. Install git, then reload this page."
    : `Page plugins need git 2.43 or newer; this PC has git ${offers.git}. Update git, then reload this page.`;
}

function reasonOf(offer: KindOffer, offers: ChangeOffers): string {
  switch (offer.reason) {
    case "no_git":
      return gitReason(offers);
    case "frozen_bundle":
      return "The desktop app cannot install Python packages. Run this command in a terminal on this PC.";
    case "desktop_app":
      return DESKTOP_APP;
    case "windows_python":
      return "On Windows, Python packages are installed with pip by hand, as docs/cli/14_plugins.md shows.";
    default:
      return NO_TERMINAL;
  }
}

export function offerOf(offers: ChangeOffers | null, family: Family): Offer {
  if (offers === null || !offers.local) {
    return { state: "none", reason: NOT_LOCAL };
  }
  // A server that gives an execution profile no offer of its own changes it as it changes a market profile.
  const offer = family === "execution-profile" ? (offers.kinds["execution-profile"] ?? offers.kinds.profile) : offers.kinds[family];
  if (offer.changes === "click") {
    return { state: "click" };
  }
  // A package, a profile or a dataset needs a paired page: `pair` when this server can show the code.
  return family !== "js" && offer.changes === "pair" ? { state: "pair" } : { state: "command", reason: reasonOf(offer, offers) };
}

/** Why an entry of a kind from a later vth has no button and no command. */
export const UNKNOWN_KIND = "This vth does not know this kind of plugin and cannot install it.";

/** What this machine offers for one item: nothing for a kind that this page does not know, whatever its family would get. */
export const itemOffer = (offers: ChangeOffers | null, item: Pick<CatalogItem, "kind"> & Partial<Pick<CatalogItem, "plugin_kind">>): Offer =>
  knownKindOf(item) === null ? { state: "none", reason: UNKNOWN_KIND } : offerOf(offers, familyOf(item.kind));

// ---- how an item stands ----

export const isBuiltIn = (item: CatalogItem): boolean => item.versions.length > 0 && item.versions.every((row) => row.built_in !== null);

/** The version an install takes is one its author withdrew: every version of the item is. */
export const isWithdrawn = (item: CatalogItem): boolean => item.versions.some((row) => row.version === item.latest && row.yanked);

export type ItemStatus = "built_in" | "not_installed" | "broken" | "current" | "update" | "pinned" | "yanked";

/** `broken`: installed, but it does not load (a page whose manifest or a file is gone, a package that fails to import). */
export function statusOf(item: CatalogItem, broken = false): ItemStatus {
  if (isBuiltIn(item)) {
    return "built_in";
  }
  if (!item.installed) {
    return "not_installed";
  }
  if (broken) {
    return "broken";
  }
  if (item.versions.some((row) => row.version === item.current && row.yanked)) {
    return "yanked";
  }
  if (item.pinned) {
    return "pinned";
  }
  return item.update_available ? "update" : "current";
}

/** Newest first: a dotted version compares number by number, a pre-release sorts before its release. */
export function compareVersions(a: string, b: string): number {
  const parts = (text: string) => {
    const [core = "", pre] = text.split("-", 2);
    return { core: core.split(".").map((part) => Number.parseInt(part, 10) || 0), pre: pre ?? null };
  };
  const left = parts(a);
  const right = parts(b);
  for (let at = 0; at < Math.max(left.core.length, right.core.length); at += 1) {
    const diff = (left.core[at] ?? 0) - (right.core[at] ?? 0);
    if (diff !== 0) {
      return diff;
    }
  }
  if (left.pre === right.pre) {
    return 0;
  }
  if (left.pre === null) {
    return 1;
  }
  if (right.pre === null) {
    return -1;
  }
  return left.pre < right.pre ? -1 : 1;
}

export const newestFirst = (versions: readonly CatalogVersion[]): CatalogVersion[] => [...versions].sort((a, b) => compareVersions(b.version, a.version));

/** What choosing `version` does: install when nothing is installed, nothing for the installed one, update to a newer
 * one; an older one is a roll back: `use` when the plugin folder holds it already (no download), else an install of
 * that catalog version. */
export function actionFor(item: CatalogItem, version: string): ChangeAction | null {
  if (!item.installed || item.current === null) {
    return "install";
  }
  if (version === item.current) {
    return null;
  }
  if (compareVersions(version, item.current) > 0) {
    return "update";
  }
  return item.kind === "js" && item.versions.some((row) => row.version === version && row.installed) ? "use" : "install";
}

export interface VersionChoice {
  version: string;
  /** Latest, Installed, Withdrawn. */
  hint: string | null;
  yanked: boolean;
  /** Null for the installed version: it is marked and cannot be chosen again. */
  action: ChangeAction | null;
}

/** The version menu: newest first, a withdrawn version only with Show yanked, or when it is the installed one or the one an
 * install takes. */
export function versionChoices(item: CatalogItem, showYanked: boolean): VersionChoice[] {
  return newestFirst(item.versions)
    .filter((row) => showYanked || !row.yanked || row.version === item.current || row.version === item.latest)
    .map((row) => {
      const marks = [row.version === item.latest ? "Latest" : null, row.version === item.current ? "Installed" : null].filter((mark): mark is string => mark !== null);
      return {
        version: row.version,
        hint: row.yanked ? "Withdrawn" : marks.length === 2 ? "Latest, installed" : (marks[0] ?? null),
        yanked: row.yanked,
        action: actionFor(item, row.version),
      };
    });
}

/** When a version came out (the latest one, unless `version` names another), or null when the repository does not say. */
export const releasedAt = (item: CatalogItem, version: string = item.latest): string | null => item.versions.find((row) => row.version === version)?.released_at ?? null;

export const hasYanked = (item: CatalogItem): boolean => item.versions.some((row) => row.yanked);

export interface RowPrimary {
  action: ChangeAction;
  version: string;
  label: string;
  /** Why it cannot be pressed, or null. */
  off: string | null;
  /** Install again is a quieter button than Install and Update. */
  tone: "primary" | "secondary";
}

/** The main button of an item whose latest version is withdrawn. */
export const INSTALL_WITHDRAWN = "Install a withdrawn version";

/** The row's main button: Install (the latest), Install again (a page that does not load), Update to the latest, or
 * nothing. */
export function primaryOf(item: CatalogItem, broken = false): RowPrimary | null {
  if (isBuiltIn(item) || knownKindOf(item) === null) {
    return null;
  }
  if (!item.installed) {
    return { action: "install", version: item.latest, label: isWithdrawn(item) ? INSTALL_WITHDRAWN : "Install", off: null, tone: isWithdrawn(item) ? "secondary" : "primary" };
  }
  if (broken && item.kind === "js") {
    return { action: "install", version: item.current ?? item.latest, label: "Install again", off: null, tone: "secondary" };
  }
  if (item.update_available || (item.pinned && item.current !== null && compareVersions(item.latest, item.current) > 0)) {
    const pinned = item.pinned ? `Pinned at ${item.current ?? ""}: unpin it to update.` : null;
    return { action: "update", version: item.latest, label: `Update to ${item.latest}`, off: pinned, tone: "primary" };
  }
  return null;
}

// ---- the command line ----

/** The command the click runs, as a person types it: built from the catalog id and version, never from author text. The
 * terminal refuses a withdrawn version without its option. */
export function cliLine(item: CatalogItem, version: string): string {
  const row = item.versions.find((candidate) => candidate.version === version);
  if (row?.built_in) {
    return `vth profiles show ${row.built_in}`;
  }
  return `vth plugins install ${displayId(item.id)} --version ${version}${row?.yanked ? " --allow-yanked" : ""}`;
}

/** The command of one change, for a page that cannot make it by click: a remove, or the install of a version. */
export function changeLine(item: CatalogItem, change: { action: ChangeAction; version: string | null }): string {
  return change.action === "remove" ? `vth plugins remove ${displayId(item.id)}` : cliLine(item, change.version ?? item.latest);
}

/** The first seven characters of a commit, as git shows them. */
export const shortCommit = (commit: string): string => commit.slice(0, 7);

/** Whether a text is a whole commit: a SHA-256, such as the hash of a file, has 64 characters. */
export const isCommit = (text: string): boolean => /^[0-9a-f]{40}$/.test(text);
