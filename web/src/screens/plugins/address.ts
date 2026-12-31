import { CATALOG_KINDS, PLUGIN_KINDS, pluginKindOfCatalog, type PluginKind } from "../../api/plugins";
import { changeText, parseChange, type ChangeAddress } from "./change";

// The addresses of the Plugins pages: the URL and its query are the view, so a reload or a pasted link brings it back.
//
//   /plugins                                    every plugin installed on this PC, of every kind: one list, no tabs
//   /plugins?kind=dataset,page                  the same with these kinds only
//   /plugins?create=1                           the same with the Create a plugin section open, at a page
//   /plugins?create=1&kind=connector            the section at another kind, over the list of that kind
//   /plugins?show=yanked                        the version menus list the withdrawn versions as well
//   /plugins?change=install:equitysi/yahoo-chart@1.0.0   the change modal: <action>:<id>@<version>
//   /plugins?change=remove:kimnt93/demo         a remove has no version
//   /plugins?item=equitysi/yahoo-chart&version=1.0.0     the detail of one plugin
//   /plugins/marketplace                        every entry of the catalog, as cards (UX-06)
//   /plugins/marketplace?q=dnse&kind=page,dataset&source=community&installed=1&sort=newest&page=2
//   /plugins/marketplace?item=kimnt93/dnse-data  the detail of one entry; the change modal opens over either
//
// `kind=` takes the ids of the kinds (profile, connector, dataset, execution, execution-profile, harness, page); a link of before them that names a
// catalog kind (`js`, `source`) reads as the kind it is. The old tabs of one Plugins page
// (`?tab=js|python|profile|dataset|all`) replace themselves: the JS tab is the list, the others are the marketplace with
// the filters they had. So does `/plugins` with another filter of the marketplace, or with a `kind=` that is not only the
// names of the kinds.

export const PLUGINS_PATH = "/plugins";
export const MARKETPLACE_PATH = "/plugins/marketplace";

export type PluginsPage = "list" | "market";

export type TierFilter = "all" | "official" | "community";

export const TIER_FILTERS: readonly TierFilter[] = ["all", "official", "community"];

/** The filters of the marketplace; the list has the kinds alone. An empty `kinds` is every kind. */
export interface ListFilters {
  kinds: PluginKind[];
  tier: TierFilter;
  installed: boolean;
  q: string;
}

export const NO_FILTERS: ListFilters = { kinds: [], tier: "all", installed: false, q: "" };

export const isFiltered = (filters: ListFilters): boolean => filters.kinds.length > 0 || filters.tier !== "all" || filters.installed || filters.q.trim() !== "";

/** The orders of the marketplace. The catalog has no install counts, so there is no Popular: an address that names it
 * reads as the order by name. */
export type MarketSort = "newest" | "name" | "installed";

export const MARKET_SORTS: readonly MarketSort[] = ["newest", "name", "installed"];

export interface PluginsAddress {
  page: PluginsPage;
  /** The Create a plugin section is open (the list only), at the one kind of `filters`, else at a page. */
  create: boolean;
  yanked: boolean;
  change: ChangeAddress | null;
  /** The filters, and the marketplace's order and page (from 1): the list has its kinds and no other filter. */
  filters: ListFilters;
  sort: MarketSort;
  pageNo: number;
  /** The item whose detail is open, and the version it shows (null: the latest). */
  item: string | null;
  version: string | null;
}

export const NO_ADDRESS: PluginsAddress = {
  page: "list",
  create: false,
  yanked: false,
  change: null,
  filters: NO_FILTERS,
  sort: "name",
  pageNo: 1,
  item: null,
  version: null,
};

/** The kinds a `kind=` names, in chip order: a catalog kind of before them is the kind it is. */
function kindsOf(text: string): PluginKind[] {
  const words = text.split(",");
  const named = new Set<PluginKind>([...PLUGIN_KINDS.filter((kind) => words.includes(kind)), ...CATALOG_KINDS.filter((kind) => words.includes(kind)).map(pluginKindOfCatalog)]);
  return PLUGIN_KINDS.filter((kind) => named.has(kind));
}

/** The kinds of the list: `kind=` with only names of the kinds. Null for anything else: that address was the marketplace's. */
function listKinds(query: URLSearchParams): PluginKind[] | null {
  const words = (query.get("kind") ?? "").split(",");
  return words.every((word) => PLUGIN_KINDS.some((kind) => kind === word)) ? kindsOf(words.join(",")) : null;
}

/** The kinds after a press on one of them, in chip order. All that the filter offers are every kind, so none is on then. */
export function toggledKinds(kinds: readonly PluginKind[], kind: PluginKind, offered: readonly PluginKind[] = PLUGIN_KINDS): PluginKind[] {
  const next = PLUGIN_KINDS.filter((candidate) => (candidate === kind) !== kinds.includes(candidate));
  return offered.every((candidate) => next.includes(candidate)) ? [] : next;
}

function filtersOf(query: URLSearchParams): ListFilters {
  const tier = query.get("source") ?? query.get("tier");
  return {
    kinds: kindsOf(query.get("kind") ?? ""),
    tier: TIER_FILTERS.find((candidate) => candidate === tier) ?? "all",
    installed: query.get("installed") === "1",
    q: query.get("q") ?? "",
  };
}

export const pageOfPath = (pathname: string): PluginsPage => (pathname.replace(/\/+$/, "") === MARKETPLACE_PATH ? "market" : "list");

export function readPluginsAddress(query: URLSearchParams, pathname: string = PLUGINS_PATH): PluginsAddress {
  const page = pageOfPath(pathname);
  const market = page === "market";
  const pageNo = Number(query.get("page") ?? "1");
  return {
    page,
    create: !market && query.get("create") === "1",
    yanked: query.get("show") === "yanked",
    change: parseChange(query.get("change")),
    filters: market ? filtersOf(query) : { ...NO_FILTERS, kinds: listKinds(query) ?? [] },
    sort: market ? (MARKET_SORTS.find((candidate) => candidate === query.get("sort")) ?? "name") : "name",
    pageNo: market && Number.isInteger(pageNo) && pageNo > 1 ? pageNo : 1,
    item: query.get("item") || null,
    version: query.get("version") || null,
  };
}

/** An id in a query: `/` stays as it is, so the address reads `kimnt93/dnse-data`. */
const idPart = (id: string): string => encodeURIComponent(id).replaceAll("%2F", "/");

/** The address of a view: the default of every setting is left out. */
export function pluginsAddress(view: Partial<PluginsAddress> = {}): string {
  const { page, create, yanked, change, filters, sort, pageNo, item, version } = { ...NO_ADDRESS, ...view };
  const market = page === "market";
  const shown = market ? filters : { ...NO_FILTERS, kinds: filters.kinds };
  const text = shown.q.trim();
  const query = [
    item ? `item=${idPart(item)}` : null,
    item && version ? `version=${encodeURIComponent(version)}` : null,
    !market && create ? "create=1" : null,
    text === "" ? null : `q=${encodeURIComponent(text)}`,
    shown.kinds.length > 0 ? `kind=${PLUGIN_KINDS.filter((kind) => shown.kinds.includes(kind)).join(",")}` : null,
    shown.tier === "all" ? null : `source=${shown.tier}`,
    shown.installed ? "installed=1" : null,
    market && sort !== "name" ? `sort=${sort}` : null,
    market && pageNo > 1 ? `page=${pageNo}` : null,
    yanked ? "show=yanked" : null,
    change ? `change=${changeText(change)}` : null,
  ].filter((part): part is string => part !== null);
  const path = market ? MARKETPLACE_PATH : PLUGINS_PATH;
  return query.length > 0 ? `${path}?${query.join("&")}` : path;
}

export const marketAddress = (view: Partial<PluginsAddress> = {}): string => pluginsAddress({ ...view, page: "market" });

/** Where an old address of the one Plugins page with tabs lands now, or null when it is not one. The JS tab is the
 * list; the other tabs, and the filters of the All tab, are the marketplace. A `kind=` with only names of the kinds is
 * the list of today. */
export function movedPluginsAddress(pathname: string, search: string): string | null {
  if (pageOfPath(pathname) !== "list" || pathname.replace(/\/+$/, "") !== PLUGINS_PATH) {
    return null;
  }
  const query = new URLSearchParams(search);
  const tab = query.get("tab");
  const oldFilters = query.has("kind") || query.has("tier") || query.has("source") || query.has("installed") || query.has("q");
  const listed = !["tier", "source", "installed", "q"].some((name) => query.has(name)) && listKinds(query) !== null;
  if (tab === null && (!oldFilters || listed)) {
    return null;
  }
  const kept = readPluginsAddress(query, MARKETPLACE_PATH);
  if (tab === "js" && !oldFilters) {
    return pluginsAddress({ ...kept, page: "list", filters: NO_FILTERS, sort: "name", pageNo: 1 });
  }
  const kinds: PluginKind[] = tab === "python" ? ["connector", "dataset", "execution"] : tab === "profile" ? ["profile"] : tab === "dataset" ? ["dataset"] : tab === "js" ? ["page"] : kept.filters.kinds;
  return marketAddress({ ...kept, filters: { ...kept.filters, kinds } });
}
