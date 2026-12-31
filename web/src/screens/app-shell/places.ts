import { BAR_PLACES, type PlaceId } from "../../design/contract/appPrefs";
import type { IconName } from "../../design/primitives";
import { SETTINGS_ROOT, settingsAddressOf } from "../app-settings/pages";
import { pathOf } from "../workspace/places";

// The places of the web below 1 024 px: the one table the bottom bar, the side rail, More, Settings and the addresses read.
// The PC has a table of its own (screens/workspace/places.ts).

export interface AppPlaceDef {
  id: PlaceId;
  label: string;
  icon: IconName;
  /** Where the place opens. */
  address: string;
}

export const APP_PLACES: Readonly<Record<PlaceId, AppPlaceDef>> = {
  chat: { id: "chat", label: "Chat", icon: "message", address: "/chat" },
  agents: { id: "agents", label: "Agents", icon: "bot", address: "/agents" },
  settings: { id: "settings", label: "Settings", icon: "settings", address: SETTINGS_ROOT },
};

/** Where the app starts, whatever the order of the places, and where every address it does not have lands. */
export const APP_START = APP_PLACES.chat.address;

/** The places in a person's order, split into those of the bar and those under More. */
export function splitPlaces(order: readonly PlaceId[]): { bar: AppPlaceDef[]; more: AppPlaceDef[] } {
  const places = order.map((id) => APP_PLACES[id]);
  return { bar: places.slice(0, BAR_PLACES), more: places.slice(BAR_PLACES) };
}

const under = (path: string, root: string): boolean => path === root || path.startsWith(`${root}/`);

/** The place an address belongs to: an agent's page is in Agents, a page of Settings in Settings. null for an address the
 * app does not have. The schedules have an address under Agents and are the PC's only. */
export function appPlaceOf(address: string): PlaceId | null {
  const path = pathOf(address);
  if (path === APP_PLACES.chat.address) {
    return "chat";
  }
  if (under(path, APP_PLACES.settings.address)) {
    return "settings";
  }
  return under(path, APP_PLACES.agents.address) && !under(path, "/agents/schedules") ? "agents" : null;
}

/** The address the app opens for any address of the web: its own, the page of Settings that has the same, or Chat. */
export function appAddressOf(address: string): string {
  const place = appPlaceOf(address);
  if (place === "settings") {
    const to = settingsAddressOf(address);
    return to === address ? address : appAddressOf(to);
  }
  // `/pair` is the address of a phone's link; its route sends it on.
  return place !== null || pathOf(address) === "/pair" ? address : APP_START;
}
