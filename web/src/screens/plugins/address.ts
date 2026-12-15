import { changeText, parseChange, type ChangeAddress } from "./change";
import { PLUGINS_TABS, type PluginsTab } from "./model";

// The addresses of the Plugins page: the URL and its query are the view, so a reload or a pasted link brings it back.
//
//   /plugins                                    All (every kind)
//   /plugins?tab=js|python|profile|dataset      Plugins, Packages, Profiles, Datasets
//   /plugins?tab=js&show=yanked                 the version menus list the withdrawn versions as well
//   /plugins?change=install:equitysi/yahoo-chart@1.0.0   the change modal: <action>:<id>@<version>
//   /plugins?change=remove:kimnt93/demo         a remove has no version

export interface PluginsAddress {
  tab: PluginsTab;
  yanked: boolean;
  change: ChangeAddress | null;
}

export function readPluginsAddress(query: URLSearchParams): PluginsAddress {
  const tab = query.get("tab");
  return {
    tab: PLUGINS_TABS.find((candidate) => candidate === tab) ?? "all",
    yanked: query.get("show") === "yanked",
    change: parseChange(query.get("change")),
  };
}

/** The address of a view: the default of every setting is left out. */
export function pluginsAddress(view: Partial<PluginsAddress> = {}): string {
  const { tab = "all", yanked = false, change = null } = view;
  const query = [tab === "all" ? null : `tab=${tab}`, yanked ? "show=yanked" : null, change ? `change=${changeText(change)}` : null].filter(
    (part): part is string => part !== null,
  );
  return query.length > 0 ? `/plugins?${query.join("&")}` : "/plugins";
}

