// Where everything lives: the sidebar's sections (Home, Research, Live trading, Bots, Schedules) and the
// system menu. Each has its views; an address belongs to one view, so the sidebar can mark it and a detail
// marks its list. The app groups the same views its own way (app-shell).

export type SectionId = "home" | "research" | "live" | "bots" | "schedules" | "system";

export interface Place {
  id: string;
  label: string;
  address: string;
  /** The paths under this view besides its own: a detail, a form. */
  also?: readonly string[] | undefined;
}

export interface Section {
  id: SectionId;
  label: string;
  /** Where the section opens. */
  address: string;
  views: readonly Place[];
}

export const SECTIONS: Record<SectionId, Section> = {
  home: {
    id: "home",
    label: "Home",
    address: "/",
    views: [{ id: "overview", label: "Overview", address: "/", also: ["/examples"] }],
  },
  research: {
    id: "research",
    label: "Research",
    address: "/alphas",
    views: [
      { id: "alphas", label: "Alphas", address: "/alphas" },
      { id: "strategies", label: "Strategies", address: "/strategies" },
      { id: "runs", label: "Runs", address: "/runs" },
      { id: "optimize", label: "Optimize", address: "/optimize" },
      { id: "data", label: "Data", address: "/datasets" },
      { id: "profiles", label: "Profiles", address: "/profiles" },
    ],
  },
  live: {
    id: "live",
    label: "Live trading",
    address: "/trading",
    views: [
      { id: "live", label: "Live", address: "/trading" },
      { id: "accounts", label: "Accounts", address: "/connectors" },
      { id: "orders", label: "Orders", address: "/trading/orders" },
      { id: "positions", label: "Positions", address: "/trading/positions" },
      { id: "logs", label: "Logs", address: "/trading/logs" },
      { id: "paper", label: "Paper", address: "/paper" },
      { id: "alerts", label: "Alerts", address: "/alerts" },
    ],
  },
  bots: {
    id: "bots",
    label: "Bots",
    address: "/bots",
    views: [
      { id: "bots", label: "All bots", address: "/bots" },
      { id: "chat", label: "Chat", address: "/chat" },
    ],
  },
  schedules: {
    id: "schedules",
    label: "Schedules",
    address: "/bots/schedules",
    views: [{ id: "schedules", label: "Schedules", address: "/bots/schedules" }],
  },
  system: {
    id: "system",
    label: "System",
    address: "/settings",
    views: [
      { id: "settings", label: "Settings", address: "/settings", also: ["/setup"] },
      { id: "devices", label: "Devices", address: "/devices", also: ["/pair"] },
      { id: "connections", label: "Connections", address: "/connections" },
      { id: "plugins", label: "Plugins", address: "/plugins" },
      { id: "tutorial", label: "Tutorial", address: "/tutorial" },
    ],
  },
};

export function pathOf(address: string): string {
  const at = address.indexOf("?");
  return at === -1 ? address : address.slice(0, at);
}

const under = (path: string, root: string): boolean => path === root || (root !== "/" && path.startsWith(`${root}/`));

/** The section and the view an address belongs to. The longest match wins, so /bots/schedules is Schedules
 * and not a bot of the Bots list. An address of no view is nobody's: Home, with nothing marked. */
export function placeOf(address: string): { section: SectionId; view: string | null } {
  const path = pathOf(address);
  let found: { section: SectionId; view: string; length: number } | null = null;
  for (const section of Object.values(SECTIONS)) {
    for (const view of section.views) {
      for (const root of [view.address, ...(view.also ?? [])]) {
        if (under(path, root) && (!found || root.length > found.length)) {
          found = { section: section.id, view: view.id, length: root.length };
        }
      }
    }
  }
  return found ? { section: found.section, view: found.view } : { section: "home", view: null };
}
