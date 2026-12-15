import { CATALOG_KINDS, type CatalogKind } from "../../api/plugins";
import { changeText, parseChange, type ChangeAddress } from "./change";
import { PLUGINS_TABS, type PluginsTab } from "./model";

// The addresses of the Plugins page: the URL and its query are the view, so a reload or a pasted link brings it back.
//
//   /plugins                                    All (every kind)
//   /plugins?tab=js|python|profile|dataset      Plugins, Packages, Profiles, Datasets
//   /plugins?kind=js,profile&tier=official&installed=1&q=yahoo   the filters of All
//   /plugins?tab=js&show=yanked                 the version menus list the withdrawn versions as well
//   /plugins?change=install:equitysi/yahoo-chart@1.0.0   the change modal: <action>:<id>@<version>
//   /plugins?change=remove:kimnt93/demo         a remove has no version
//   /plugins?item=kimnt93/dnse-data&version=1.0.0&tab=js   the detail of one item; the list's query travels with it

export type TierFilter = "all" | "official" | "community";

export const TIER_FILTERS: readonly TierFilter[] = ["all", "official", "community"];

/** The filters of the All tab. An empty `kinds` is every kind. */
export interface ListFilters {
  kinds: CatalogKind[];
  tier: TierFilter;
  installed: boolean;
  q: string;
}

export const NO_FILTERS: ListFilters = { kinds: [], tier: "all", installed: false, q: "" };

export const isFiltered = (filters: ListFilters): boolean => filters.kinds.length > 0 || filters.tier !== "all" || filters.installed || filters.q.trim() !== "";

export interface PluginsAddress {
  tab: PluginsTab;
  yanked: boolean;
  change: ChangeAddress | null;
  /** The All tab's filters; none on the other tabs. */
  filters: ListFilters;
  /** The item whose detail is open, and the version it shows (null: the latest). */
  item: string | null;
  version: string | null;
}

function filtersOf(query: URLSearchParams): ListFilters {
  const named = (query.get("kind") ?? "").split(",");
  const tier = query.get("tier");
  return {
    kinds: CATALOG_KINDS.filter((kind) => named.includes(kind)),
    tier: TIER_FILTERS.find((candidate) => candidate === tier) ?? "all",
    installed: query.get("installed") === "1",
    q: query.get("q") ?? "",
  };
}

export function readPluginsAddress(query: URLSearchParams): PluginsAddress {
  const tab = query.get("tab");
  const found = PLUGINS_TABS.find((candidate) => candidate === tab) ?? "all";
  return {
    tab: found,
    yanked: query.get("show") === "yanked",
    change: parseChange(query.get("change")),
    filters: found === "all" ? filtersOf(query) : NO_FILTERS,
    item: query.get("item") || null,
    version: query.get("version") || null,
  };
}

/** An id in a query: `/` stays as it is, so the address reads `kimnt93/dnse-data`. */
const idPart = (id: string): string => encodeURIComponent(id).replaceAll("%2F", "/");

/** The address of a view: the default of every setting is left out. */
export function pluginsAddress(view: Partial<PluginsAddress> = {}): string {
  const { tab = "all", yanked = false, change = null, filters = NO_FILTERS, item = null, version = null } = view;
  const shown = tab === "all" ? filters : NO_FILTERS;
  const text = shown.q.trim();
  const query = [
    item ? `item=${idPart(item)}` : null,
    item && version ? `version=${encodeURIComponent(version)}` : null,
    tab === "all" ? null : `tab=${tab}`,
    shown.kinds.length > 0 ? `kind=${CATALOG_KINDS.filter((kind) => shown.kinds.includes(kind)).join(",")}` : null,
    shown.tier === "all" ? null : `tier=${shown.tier}`,
    shown.installed ? "installed=1" : null,
    text === "" ? null : `q=${encodeURIComponent(text)}`,
    yanked ? "show=yanked" : null,
    change ? `change=${changeText(change)}` : null,
  ].filter((part): part is string => part !== null);
  return query.length > 0 ? `/plugins?${query.join("&")}` : "/plugins";
}
