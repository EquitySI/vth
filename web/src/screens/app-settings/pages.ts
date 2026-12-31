import type { IconName } from "../../design/primitives";
import { renamedAddress } from "../workspace/renamed";

// The pages of Settings below 1 024 px, each with an address of its own (`/settings/tabs`): the one table the list, the
// pages and the routes read, and how these addresses and the tabs of the PC's Settings (`?tab=theme`) become each other.

export type SettingsPageId = "appearance" | "tabs" | "troubleshooting" | "about";

export const SETTINGS_PAGES: Readonly<Record<SettingsPageId, { title: string; icon: IconName; /** The PC's address of what the page shows. */ pc: string }>> = {
  appearance: { title: "Appearance", icon: "sun", pc: "/settings?tab=theme" },
  tabs: { title: "Tabs", icon: "panelBottom", pc: "/settings" },
  troubleshooting: { title: "Troubleshooting", icon: "wifi", pc: "/settings" },
  about: { title: "About", icon: "info", pc: "/settings" },
};

export const SETTINGS_PAGE_IDS = Object.keys(SETTINGS_PAGES) as SettingsPageId[];

export const SETTINGS_ROOT = "/settings";

export function settingsPageAddress(page: SettingsPageId): string {
  return `${SETTINGS_ROOT}/${page}`;
}

/** The page a path names; null for the list and for a page that does not exist. */
export function settingsPageOf(path: string): SettingsPageId | null {
  return SETTINGS_PAGE_IDS.find((page) => path === settingsPageAddress(page) || path === `${settingsPageAddress(page)}/`) ?? null;
}

/** The tabs of the PC's Settings that have a page here. The others (the harnesses, the examples) are the PC's only. */
const PAGE_OF_TAB = new Map<string | null, SettingsPageId>([
  ["general", "about"],
  ["theme", "appearance"],
  ["language", "appearance"],
]);

/** Where an address of Settings lands below 1 024 px: its own page, the page that has what the PC's tab shows, or the list.
 * The old `?section=` first becomes what it is on the PC, which for the data is no address of Settings. */
export function settingsAddressOf(address: string): string {
  const renamed = renamedAddress(address);
  if (renamed !== null) {
    return renamed.startsWith(SETTINGS_ROOT) ? settingsAddressOf(renamed) : renamed;
  }
  const [path = "", search = ""] = address.split("?");
  if (path !== SETTINGS_ROOT) {
    return settingsPageOf(path) ? address : SETTINGS_ROOT;
  }
  const query = new URLSearchParams(search);
  const page = PAGE_OF_TAB.get(query.get("tab"));
  if (page) {
    return settingsPageAddress(page);
  }
  return query.has("tab") || query.has("harness") ? SETTINGS_ROOT : address;
}
