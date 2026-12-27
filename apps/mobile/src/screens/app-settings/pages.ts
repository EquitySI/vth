import { APP_PLACES } from "../app-shell/places";
import type { IconName } from "../../design/primitives";

// The pages of the app's Settings, each with an address of its own (`/settings/feed`): the one table the list, the pages and
// the routes read.

export type SettingsPageId = "appearance" | "tabs" | "feed" | "agent-view" | "new-chat" | "voice" | "notifications" | "example-fund" | "troubleshooting" | "about";

export const SETTINGS_PAGES: Readonly<Record<SettingsPageId, { title: string; icon: IconName }>> = {
  appearance: { title: "Appearance", icon: "sun" },
  tabs: { title: "Tabs", icon: "panelBottom" },
  // Not "Feed": that is a place, and here only its cards are chosen.
  feed: { title: "Feed cards", icon: "home" },
  "agent-view": { title: "Agent view", icon: "bot" },
  "new-chat": { title: "New chats", icon: "message" },
  voice: { title: "Voice", icon: "mic" },
  notifications: { title: "Notifications", icon: "bell" },
  "example-fund": { title: "Example fund", icon: "sparkles" },
  troubleshooting: { title: "Troubleshooting", icon: "wifi" },
  about: { title: "About", icon: "info" },
};

export const SETTINGS_ROOT = APP_PLACES.settings.address;

/** What a landscape tablet shows beside the list while no page is chosen. */
export const FIRST_SETTINGS_PAGE: SettingsPageId = "appearance";

export function settingsPageOf(name: string | undefined): SettingsPageId | null {
  return name !== undefined && Object.hasOwn(SETTINGS_PAGES, name) ? (name as SettingsPageId) : null;
}

export function settingsPageAddress(page: SettingsPageId): string {
  return `${SETTINGS_ROOT}/${page}`;
}

/** The web's tabs (`/settings?tab=general`) as pages of the app: a link of an alert or of a chat can name one. The harness
 * table is the PC's only. */
const PAGE_OF_TAB: Readonly<Record<string, SettingsPageId>> = { general: "about", theme: "appearance", language: "appearance", examples: "example-fund" };

/** The app's page for a tab of the web's Settings; null when it names none. */
export function pageOfTab(tab: string | undefined): SettingsPageId | null {
  return tab !== undefined && Object.hasOwn(PAGE_OF_TAB, tab) ? (PAGE_OF_TAB[tab] ?? null) : null;
}
