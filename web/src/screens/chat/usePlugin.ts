import { useQuery } from "@tanstack/react-query";
import { readCatalog, readOffers, type CatalogItem, type ChangeOffers } from "../../api/plugins";
import { usePluginsAvailable } from "../../plugins/available";
import { pluginsAddress } from "../plugins/address";
import { NOT_LOCAL, cliLine, familyOf, isClickable, offerOf, spelled } from "../plugins/model";

// What the page can offer for a plugin that a chat or an agent needs: the same rules as the Plugins page, which owns the
// review and the install. Here a press only opens that review; nothing here installs.

/** `install`: the button opens the review at `address`. `command`: this page changes nothing by click, `reason` says why and
 * `line` is what to type. `elsewhere`: a phone, a tablet or another computer, which changes no plugin. `restart`: it is
 * installed and vth has not loaded it yet. `installed`: it is here and does not run. `unlisted`: the catalog does not have it. */
export type PluginOffer =
  | { state: "loading" }
  | { state: "install"; address: string }
  | { state: "command"; reason: string; line: string }
  | { state: "elsewhere"; reason: string }
  | { state: "restart" }
  | { state: "installed" }
  | { state: "unlisted" };

export function pluginOffer(entry: CatalogItem | null, offers: ChangeOffers | null, here: boolean): PluginOffer {
  if (entry?.restart_pending) {
    return { state: "restart" };
  }
  if (entry?.installed) {
    return { state: "installed" };
  }
  if (!here) {
    return { state: "elsewhere", reason: NOT_LOCAL };
  }
  if (entry === null) {
    return { state: "unlisted" };
  }
  const offer = offerOf(offers, familyOf(entry.kind));
  if (isClickable(offer)) {
    return { state: "install", address: pluginsAddress({ change: { action: "install", id: entry.id, version: entry.latest } }) };
  }
  return offer.state === "command" ? { state: "command", reason: offer.reason, line: cliLine(entry, entry.latest) } : { state: "elsewhere", reason: NOT_LOCAL };
}

export interface PluginLook {
  /** The plugin's title in the catalog; its id while the catalog has not come, or does not list it. */
  title: (plugin: string) => string;
  offer: (plugin: string) => PluginOffer;
}

/** The catalog and what this machine offers by click, each read once and shared with the Plugins page's own detail. */
export function usePluginLook(enabled = true): PluginLook {
  const here = usePluginsAvailable();
  const options = { enabled, retry: false, refetchOnWindowFocus: false, staleTime: 15_000 } as const;
  const catalog = useQuery({ queryKey: ["plugins", "catalog", "all"], queryFn: ({ signal }) => readCatalog(signal), ...options });
  const offers = useQuery({ queryKey: ["plugins", "offers"], queryFn: ({ signal }) => readOffers(signal), ...options });
  const entryOf = (plugin: string): CatalogItem | null => catalog.data?.entries?.find((item) => spelled(item.id) === spelled(plugin)) ?? null;
  return {
    title: (plugin) => entryOf(plugin)?.title || plugin,
    offer: (plugin) => (enabled && here && (catalog.isPending || offers.isPending) ? { state: "loading" } : pluginOffer(entryOf(plugin), offers.data ?? null, here)),
  };
}
