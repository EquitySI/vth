import { PLUGIN_KINDS, pluginKindOf, pluginKindOfCatalog, type CatalogItem, type CatalogKind, type CatalogVersion, type ChangeAction, type ChangeOffers, type KindOffer, type PluginKind } from "../../api/plugins";

// What the Plugins page does with the catalog (PLG-15, PLG-29 design): the id as a person reads it, the kind's family
// and chip, what this machine offers per kind, how a row stands, which versions the menu offers and what each one does,
// and the command line under an item. Pure functions of the catalog and of `GET /api/v1/plugins/changes`.

/** The owner of the official items: the lower-cased login of the EquitySI organisation. */
export const OFFICIAL_OWNER = "equitysi";

/** `kimnt93/ppo` for the package id `kimnt93.ppo`; a plugin, profile or dataset id as it is. */
export const displayId = (id: string): string => id.replace(/^([a-z0-9-]+)\.(?=[a-z0-9])/, "$1/");

/** The owner part of an id; null when there is none. */
export function ownerOf(id: string): string | null {
  return /^([a-z0-9-]+)[/.]/.exec(id)?.[1] ?? null;
}

/** The part after the owner. */
export function slugOf(id: string): string {
  return /^[a-z0-9-]+[/.](.+)$/.exec(id)?.[1] ?? id;
}

/** The four groups the change API knows a catalog kind by (`kinds` of `plugins/changes`, `kind` of a change): `js` is
 * a page, `python` every package (a connector, a package dataset, an execution algorithm). Never shown: the page shows
 * the five kinds. */
export type Family = "js" | "python" | "profile" | "dataset";

export function familyOf(kind: CatalogKind): Family {
  switch (kind) {
    case "js":
      return "js";
    case "profile":
      return "profile";
    case "dataset":
      return "dataset";
    default:
      return "python";
  }
}

/** The five kinds the page shows, in chip order. */
export const KINDS: readonly PluginKind[] = PLUGIN_KINDS;

/** The word on a kind's chip. */
export const KIND_LABEL: Record<PluginKind, string> = {
  profile: "Profile",
  connector: "Connector",
  dataset: "Dataset",
  execution: "Execution",
  page: "Page",
};

/** The icon beside it: a shape as well as the word, never colour alone. */
export const KIND_ICON = {
  profile: "sliders",
  connector: "plug",
  dataset: "database",
  execution: "layers",
  page: "puzzle",
} as const satisfies Record<PluginKind, string>;

/** The kind an item or a catalog kind is shown as: one of the five. */
export const shownKind = (of: CatalogKind | PluginKind | Pick<CatalogItem, "kind" | "plugin_kind">): PluginKind =>
  typeof of === "string" ? pluginKindOfCatalog(of) : pluginKindOf(of);

export type PluginsTab = "all" | Family;

export const PLUGINS_TABS: readonly PluginsTab[] = ["all", "js", "python", "profile", "dataset"];

export const itemsOfTab = (items: readonly CatalogItem[], tab: PluginsTab): CatalogItem[] =>
  tab === "all" ? [...items] : items.filter((item) => familyOf(item.kind) === tab);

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
  const offer = offers.kinds[family];
  if (offer.changes === "click") {
    return { state: "click" };
  }
  // A package, a profile or a dataset needs a paired page: `pair` when this server can show the code.
  return family !== "js" && offer.changes === "pair" ? { state: "pair" } : { state: "command", reason: reasonOf(offer, offers) };
}

// ---- how an item stands ----

export const isBuiltIn = (item: CatalogItem): boolean => item.versions.length > 0 && item.versions.every((row) => row.built_in !== null);

export type ItemStatus = "built_in" | "not_installed" | "broken" | "current" | "update" | "pinned" | "yanked";

/** `broken`: installed, but the host cannot load it (a JS plugin whose manifest or a file is gone). */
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

/** The version menu: newest first, a withdrawn version only with Show yanked (or when it is the installed one). */
export function versionChoices(item: CatalogItem, showYanked: boolean): VersionChoice[] {
  return newestFirst(item.versions)
    .filter((row) => showYanked || !row.yanked || row.version === item.current)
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

/** The row's main button: Install (the latest), Install again (one that does not load), Update to the latest, or
 * nothing. */
export function primaryOf(item: CatalogItem, broken = false): RowPrimary | null {
  if (isBuiltIn(item)) {
    return null;
  }
  if (!item.installed) {
    return { action: "install", version: item.latest, label: "Install", off: null, tone: "primary" };
  }
  if (broken) {
    return { action: "install", version: item.current ?? item.latest, label: "Install again", off: null, tone: "secondary" };
  }
  if (item.update_available || (item.pinned && item.current !== null && compareVersions(item.latest, item.current) > 0)) {
    const pinned = item.pinned ? `Pinned at ${item.current ?? ""}: unpin it to update.` : null;
    return { action: "update", version: item.latest, label: `Update to ${item.latest}`, off: pinned, tone: "primary" };
  }
  return null;
}

// ---- the command line ----

/** The command the click runs, as a person types it: built from the catalog id and version, never from author text. */
export function cliLine(item: CatalogItem, version: string): string {
  const row = item.versions.find((candidate) => candidate.version === version);
  if (row?.built_in) {
    return `vth profiles show ${row.built_in}`;
  }
  return `vth plugins install ${displayId(item.id)} --version ${version}`;
}

/** The command of one change, for a page that cannot make it by click: a remove, or the install of a version. */
export function changeLine(item: CatalogItem, change: { action: ChangeAction; version: string | null }): string {
  return change.action === "remove" ? `vth plugins remove ${displayId(item.id)}` : cliLine(item, change.version ?? item.latest);
}

/** The first seven characters of a commit, as git shows them. */
export const shortCommit = (commit: string): string => commit.slice(0, 7);
