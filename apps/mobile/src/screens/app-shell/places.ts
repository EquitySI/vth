import { BAR_PLACES, type PlaceId } from "../../design/contract/appPrefs";
import { useLang, type IconName } from "../../design/primitives";

// The places of the phone and tablet app: the one table the tab bar, the side rail, the More sheet and the routes read.
// A place has an address; everything under it (`/agents/father`) belongs to it.

export interface AppPlaceDef {
  id: PlaceId;
  label: string;
  /** Its Vietnamese name, where the English word already means something else in the catalog ("Feed" is a price feed on
   * the PC). Read a name with `usePlaceName`. */
  vi?: string | undefined;
  icon: IconName;
  address: string;
  /** Addresses of its own beside `address` and what is under it. */
  also?: readonly string[] | undefined;
}

export const APP_PLACES: Readonly<Record<PlaceId, AppPlaceDef>> = {
  feed: { id: "feed", label: "Feed", vi: "Bảng tin", icon: "home", address: "/" },
  agents: { id: "agents", label: "Agents", icon: "bot", address: "/agents" },
  chats: { id: "chats", label: "Chats", icon: "message", address: "/chat" },
  live: { id: "live", label: "Live", icon: "zap", address: "/live" },
  activity: { id: "activity", label: "Activity", icon: "bell", address: "/activity" },
  schedules: { id: "schedules", label: "Schedules", icon: "calendar", address: "/agents/schedules" },
  usage: { id: "usage", label: "Usage", icon: "chart", address: "/usage" },
  // The paired computers open from the line under a title and from Settings; they are not a place of the bar.
  settings: { id: "settings", label: "Settings", icon: "settings", address: "/settings", also: ["/computers"] },
};

/** The name of a place in the person's language. */
export function usePlaceName(): (id: PlaceId) => string {
  const { lang } = useLang();
  return (id) => {
    const { label, vi } = APP_PLACES[id];
    return lang === "vi" ? (vi ?? label) : label;
  };
}

/** Where the app starts, and where every address it does not have lands. */
export const APP_START = APP_PLACES.feed.address;

/** The places in a person's order, split into those of the bar and those under More. */
export function splitPlaces(order: readonly PlaceId[]): { bar: AppPlaceDef[]; more: AppPlaceDef[] } {
  const places = order.map((id) => APP_PLACES[id]);
  return { bar: places.slice(0, BAR_PLACES), more: places.slice(BAR_PLACES) };
}

const pathOf = (address: string): string => address.split(/[?#]/)[0] || APP_START;
const under = (path: string, root: string): boolean => path === root || path.startsWith(`${root}/`);

/** The place an address belongs to: the longest match wins, so `/agents/schedules` is Schedules and not an agent. null
 * for a page without a place, and for pairing, which is drawn without the shell. */
export function appPlaceOf(address: string): PlaceId | null {
  const path = pathOf(address);
  let found: { id: PlaceId; length: number } | null = null;
  for (const place of Object.values(APP_PLACES)) {
    for (const root of [place.address, ...(place.also ?? [])]) {
      if (under(path, root) && root.length > (found?.length ?? 0)) {
        found = { id: place.id, length: root.length };
      }
    }
  }
  return found?.id ?? null;
}

/** An address of the web, or of the app before, whose page the app has under a name of its own. The query goes along. */
const SAME_PAGE: Readonly<Record<string, string>> = {
  "/feed": APP_PLACES.feed.address,
  "/bots": APP_PLACES.agents.address,
  "/schedules": APP_PLACES.schedules.address,
  "/schedules/runs": APP_PLACES.schedules.address,
  "/bots/schedules": APP_PLACES.schedules.address,
  "/alerts": APP_PLACES.activity.address,
  "/trading": APP_PLACES.live.address,
  "/paper": APP_PLACES.live.address,
  // One account (`?account=<key>`) opens in Live.
  "/connectors": APP_PLACES.live.address,
  "/live/accounts": APP_PLACES.live.address,
};

/** One schedule: over the list on a phone, beside it on a wide screen. */
export function scheduleAddress(agent: string, id: string): string {
  return `${APP_PLACES.schedules.address}?schedule=${encodeURIComponent(`${agent}:${id}`)}`;
}

/** One account: over the list of Live on a phone, beside it on a wide screen. */
export function accountAddress(key: string): string {
  return `${APP_PLACES.live.address}?account=${encodeURIComponent(key)}`;
}

export function agentAddress(id: string, tab?: string): string {
  return `${APP_PLACES.agents.address}/${encodeURIComponent(id)}${tab ? `?tab=${tab}` : ""}`;
}

function decoded(segment: string): string {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

/** A bot's pages of the app before: the bot itself, its chat, memory and schedules, and one schedule. */
const OLD_BOT = /^\/bots\/([^/]+)(?:\/(chat|memory|schedules|schedule\/([^/]+)))?$/;
const TAB_OF: Readonly<Record<string, string>> = { chat: "chats", memory: "memory", schedules: "schedules" };

/** The address the app opens for any address: the same page under the app's name, its own, or the Feed. */
export function appAddressOf(address: string): string {
  const path = pathOf(address);
  const same = SAME_PAGE[path];
  if (same !== undefined) {
    return `${same}${address.slice(path.length)}`;
  }
  const old = OLD_BOT.exec(path);
  if (old) {
    const [, id = "", page, schedule] = old;
    return schedule === undefined ? agentAddress(decoded(id), page && TAB_OF[page]) : scheduleAddress(decoded(id), decoded(schedule));
  }
  return appPlaceOf(path) !== null || under(path, "/pair") ? address : APP_START;
}

/** Where an address leads that no route has. One under a place (`/agents/scout/files`) opens the place. Never the address
 * itself: the app would turn in a circle. */
export function landingOf(address: string): string {
  const path = pathOf(address);
  const place = appPlaceOf(path);
  const ways = [appAddressOf(address), place === null ? APP_START : APP_PLACES[place].address];
  return ways.find((way) => pathOf(way) !== path) ?? APP_START;
}
