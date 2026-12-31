import { installedTier, knownKindOf, PLUGIN_KINDS, pluginKindOf, pluginKindOfCatalog, type CatalogItem, type CatalogKind, type JsPluginItem, type PluginKind } from "../../api/plugins";
import { OFFICIAL_OWNER } from "../../design/contract/pluginIds";
import { isBuiltIn, spelled, type InstalledRow } from "./model";

// What the Plugins page lists (FINAL-7402): every plugin this machine has, of every kind and however it was installed,
// each once. Three reads say it: the installed entries of the catalog, the pages the host reads (`vth plugins js-list`) and
// the installed rows of `vth plugins list`, which has the packages, the profiles and the datasets. Pure functions.

/** A row of the Plugins page. */
export interface InstalledItem extends CatalogItem {
  /** The catalog does not list it: a terminal installed it from a folder or another repository, and only a terminal changes it. */
  elsewhere?: true;
  /** What `vth plugins list` says it adds, from its rows of the item's own kind. */
  provides?: string[];
  /** The permissions of the installed page, as the host reads them; left out for a page it did not read or load. */
  asks?: string[];
}

type HostedPage = Pick<JsPluginItem, "id"> & Partial<JsPluginItem>;

/** The id the catalog has for a row: a package is `<owner>.<slug>`, any other `<owner>/<name>`. */
const idOf = (row: InstalledRow): string => (row.owner && row.slug ? `${row.owner}${row.group ? "." : "/"}${row.slug}` : row.name);

function kindOf(row: InstalledRow): CatalogKind {
  if (row.kind === "dataset") {
    return row.group ? "source" : "dataset";
  }
  // A kind that this page does not know stays what it is; only a row that names none is taken for a connector.
  return (row.kind || "connector") as CatalogKind;
}

function elsewhere(id: string, kind: CatalogKind, over: Partial<CatalogItem>): InstalledItem {
  const owner = id.split(/[/.]/)[0] ?? "";
  const name = id.slice(owner.length + 1) || id;
  return {
    id, owner, name, title: name, kind, plugin_kind: pluginKindOfCatalog(kind), tier: "community", summary: "", tags: [], license: null, support_url: null, hosts: [], permissions: [], cover: null,
    source: "", repo_url: "", folder: null, wheels: [], latest: "", versions: [], installed: true, current: null, pinned: false, update_available: false, elsewhere: true, ...over,
  };
}

/** Every installed plugin once, in the order of the kinds and then of the catalog. `busy` are the ids with a change that
 * runs or just ended: such a row stays, installed or not, so the person sees how it went. A part that was not read yet is
 * left out. What is built into vth is no plugin that a person installed. */
export function installedItems(entries: readonly CatalogItem[], pages: readonly HostedPage[] | null, rows: readonly InstalledRow[] | null, busy: ReadonlySet<string> = new Set()): InstalledItem[] {
  const held = (rows ?? []).filter((row) => row.installed);
  const here = new Map([...(pages ?? []).map((page) => [page.id, page.version] as const), ...held.map((row) => [idOf(row), row.version] as const)].map(([id, version]) => [spelled(id), version ?? null]));
  const every: InstalledItem[] = [
    // A plugin that the catalog lists and did not see installed when it was read is still the catalog's plugin.
    ...entries
      .filter((item) => !isBuiltIn(item))
      .map((item) => (!item.installed && here.has(spelled(item.id)) ? { ...item, installed: true, current: here.get(spelled(item.id)) ?? null } : item))
      .filter((item) => item.installed || busy.has(item.id)),
    ...held.map((row) =>
      elsewhere(idOf(row), kindOf(row), {
        tier: row.tier ?? (row.owner === OFFICIAL_OWNER ? "official" : "community"),
        current: row.version ?? null,
        pinned: row.pinned ?? false,
        ...(row.included ? { included: true } : {}),
      }),
    ),
    ...(pages ?? []).map((page) => elsewhere(page.id, "js", { title: page.title ?? page.id, tier: installedTier(page), current: page.version ?? null })),
  ];
  const reported = (item: InstalledItem): InstalledItem => {
    const kind = pluginKindOf(item);
    const read = kind === "page" ? pages?.find((page) => page.id === item.id && page.status === "ok") : undefined;
    const provides = held.filter((row) => spelled(idOf(row)) === spelled(item.id) && pluginKindOfCatalog(kindOf(row)) === kind).flatMap((row) => row.provides ?? []);
    return { ...item, ...(provides.length > 0 ? { provides } : {}), ...(read?.permissions ? { asks: read.permissions } : {}) };
  };
  const seen = new Set<string>();
  const once = every.filter((item) => !seen.has(spelled(item.id)) && seen.add(spelled(item.id)));
  const rank = (item: CatalogItem) => {
    const kind = knownKindOf(item);
    return kind === null ? PLUGIN_KINDS.length : PLUGIN_KINDS.indexOf(kind);
  };
  return once.map(reported).sort((a, b) => rank(a) - rank(b));
}

/** How many plugins this machine has: the rows of the list. Null while one of the three reads is not known: a part of the
 * number would be a wrong number. */
export function installedCount(entries: readonly CatalogItem[] | null, pages: readonly HostedPage[] | null, rows: readonly InstalledRow[] | null): number | null {
  return entries === null || pages === null || rows === null ? null : installedItems(entries, pages, rows).length;
}

/** The installed plugins that do not load, by the id of the list, with why: the pages by the host, the rest by
 * `vth plugins list`. */
export function brokenItems(entries: readonly CatalogItem[], pages: readonly Pick<JsPluginItem, "id" | "status" | "error">[], rows: readonly InstalledRow[]): Map<string, string | null> {
  const ids = new Map(entries.map((item) => [spelled(item.id), item.id]));
  return new Map([
    ...pages.filter((page) => page.status === "broken").map((page): [string, string | null] => [page.id, page.error]),
    ...rows.filter((row) => row.installed && row.status === "broken").map((row): [string, string | null] => [ids.get(spelled(idOf(row))) ?? idOf(row), row.error ?? null]),
  ]);
}

/** The items of the kinds that are on; none on is every kind. */
export const ofKinds = (items: readonly InstalledItem[], kinds: readonly PluginKind[]): InstalledItem[] => items.filter((item) => kinds.length === 0 || kinds.includes(pluginKindOf(item)));

/** How many items each of the kinds has, 0 as well. */
export const kindCounts = (items: readonly InstalledItem[]): Record<PluginKind, number> =>
  Object.fromEntries(PLUGIN_KINDS.map((kind) => [kind, items.filter((item) => pluginKindOf(item) === kind).length])) as Record<PluginKind, number>;

/** What a kind says of itself in its row: a word and its value. `code` marks a value that is ids, not words. */
export interface KindFact {
  label: string;
  value: string;
  code: boolean;
}

/** What matters of an installed plugin by its kind: the market of a profile, the venues of a connector, the algorithms of
 * an execution package, the harnesses of a harness plugin, what a page may read and where it opens. What no answer reports is left out: so a dataset, whose
 * feeds nothing reports, has none, and a page that the host did not read never says that it asks for nothing. */
export function factsOf(item: InstalledItem, broken = false): KindFact[] {
  const named = (label: string, ids: readonly string[]): KindFact[] => (ids.length > 0 ? [{ label, value: ids.join(", "), code: true }] : []);
  switch (pluginKindOf(item)) {
    case "profile":
      return named("Market", item.provides ?? (item.adds ? [item.adds] : []));
    case "connector":
      return named("Venues", [...new Set((item.provides ?? []).map((one) => one.split(":")[0] ?? one))]);
    case "execution":
      return named("Algorithms", item.provides ?? []);
    case "execution-profile":
      return named("Profile id", item.provides ?? (item.adds ? [item.adds] : []));
    case "harness":
      return named("Harness", item.provides ?? []);
    case "page":
      return broken
        ? []
        : [
            ...(item.asks?.length === 0 ? [{ label: "Permissions", value: "None", code: false }] : named("Permissions", item.asks ?? item.permissions)),
            { label: "Opens in", value: "Its own tab in the left bar", code: false },
          ];
    default:
      return [];
  }
}
