import type { ThemePref } from "./settings";

// What a person changes in the web below 1 024 px, and only in this browser (FINAL-6901): the order of the places and the
// theme. No server call: `src/lib/appPrefsStore.ts` keeps them. The language is the app's own (`useLang`).

/** The places of the web below 1 024 px. */
export type PlaceId = "chat" | "agents" | "settings";

/** The order a new browser has. */
export const DEFAULT_TABS: readonly PlaceId[] = ["chat", "agents", "settings"];

/** How many places the bar has room for; the others are under More. */
export const BAR_PLACES = 4;

export interface AppPrefs {
  /** Every place once. */
  tabs: readonly PlaceId[];
  theme: ThemePref;
}

/** What a screen gets: the preferences, and a change of some. */
export interface AppPrefsState {
  prefs: AppPrefs;
  change: (part: Partial<AppPrefs>) => void;
}

/** Every place once, from whatever was kept: what is not a place is dropped, and a place it does not name comes after the
 * others. An older or a damaged entry never breaks the app. */
export function orderedTabs(value: unknown): PlaceId[] {
  const asked = Array.isArray(value) ? value.filter((id): id is PlaceId => DEFAULT_TABS.some((place) => place === id)) : [];
  return [...new Set<PlaceId>([...asked, ...DEFAULT_TABS])];
}

/** Whether the places are in the order a new browser has: a Reset has nothing to put back. */
export function isDefaultOrder(tabs: readonly PlaceId[]): boolean {
  return tabs.every((id, at) => id === DEFAULT_TABS[at]);
}
