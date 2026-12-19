// Where everything lives: the left bar's five entries (Home, Research, Live, Schedules, Agents), then one entry per
// installed JS plugin, and the system menu at its foot. Research, Live and Schedules have views, drawn as the tabs of their pages; an
// address belongs to one view, so the left bar and the tabs can mark it and a detail marks its list. The views are not
// written here: each route of the app that has a `handle` (Spec 16 section 13.1) is one, in the place its `order`
// gives, so a package that adds a route adds its tab and its palette entry with it.

export type SectionId = "home" | "research" | "live" | "schedules" | "agents";

export const SECTION_IDS: readonly SectionId[] = ["home", "research", "live", "schedules", "agents"];

export const SECTION_LABELS: Record<SectionId, string> = {
  home: "Home",
  research: "Research",
  live: "Live",
  schedules: "Schedules",
  agents: "Agents",
};

/** What a route says of itself (Spec 16 section 13.1): the same in every package that adds a route. */
export interface ViewHandle {
  section: SectionId;
  view: string;
  label: string;
  /** The place of the view in its section, counted from 1. */
  order: number;
  /** A place of the section that has no tab (Chat): the address belongs to the section, its tab row marks none. */
  tab?: false | undefined;
}

export interface Place {
  id: string;
  label: string;
  address: string;
  tab?: false | undefined;
}

export interface Section {
  id: SectionId;
  label: string;
  /** Where the section opens: its first view (Research's Summary, Live's summary, the Agents list). */
  address: string;
  views: readonly Place[];
}

export type Sections = Record<SectionId, Section>;

/** The sections as the routes with a handle make them: each view in the place its `order` gives. */
export function sectionsOf(views: readonly (ViewHandle & { address: string })[]): Sections {
  const make = (id: SectionId): Section => {
    const own = views
      .filter((view) => view.section === id)
      .sort((a, b) => a.order - b.order)
      .map((view): Place => ({ id: view.view, label: view.label, address: view.address, ...(view.tab === false ? { tab: false } : {}) }));
    return { id, label: SECTION_LABELS[id], address: own[0]?.address ?? "/", views: own };
  };
  return { home: make("home"), research: make("research"), live: make("live"), schedules: make("schedules"), agents: make("agents") };
}

/** The views of Research whose tabs keep `?period=` in their address, so the period follows the person across them. */
export const PERIOD_VIEWS: readonly string[] = ["summary", "alphas", "runs", "optimize", "strategies"];

/** The views of Research whose page has the period picker at the end of its header's actions (not Datasets, not
 * Profiles). Alphas carries the period but draws no picker: its list does not read it yet. */
export const PICKER_VIEWS: readonly string[] = ["summary", "runs", "optimize", "strategies"];

/** The views drawn as tabs: the section's views that are not marked `tab: false`. Home has none, and a section with one
 * view (Agents, whose Chat is no tab) has no row of one tab under its title. */
export function tabsOf(sections: Sections, id: SectionId): readonly Place[] {
  const tabs = id === "home" ? [] : sections[id].views.filter((view) => view.tab !== false);
  return tabs.length > 1 ? tabs : [];
}

export function pathOf(address: string): string {
  const at = address.indexOf("?");
  return at === -1 ? address : address.slice(0, at);
}

const under = (path: string, root: string): boolean => path === root || (root !== "/" && path.startsWith(`${root}/`));

/** The section and the view an address belongs to. The longest match wins, so /schedules/runs is Runs and not
 * the Schedules list. An address of no view is nobody's: Home, with nothing marked. */
export function placeOf(sections: Sections, address: string): { section: SectionId; view: string | null } {
  const path = pathOf(address);
  let found: { section: SectionId; view: string; length: number } | null = null;
  for (const id of SECTION_IDS) {
    for (const view of sections[id].views) {
      if (under(path, view.address) && (!found || view.address.length > found.length)) {
        found = { section: id, view: view.id, length: view.address.length };
      }
    }
  }
  return found ? { section: found.section, view: found.view } : { section: "home", view: null };
}

/** The installed JS plugin whose own page an address is (`/plugins/<owner>/<name>`), as `<owner>/<name>`; null for any
 * other address. `js` is no owner: `/plugins/js/<name>` is the old address, which replaces itself. */
export function pluginOf(address: string): string | null {
  const plugin = /^\/plugins\/([^/]+)\/([^/]+)$/.exec(pathOf(address));
  if (!plugin || plugin[1] === "js") {
    return null;
  }
  return `${decodeURIComponent(plugin[1] ?? "")}/${decodeURIComponent(plugin[2] ?? "")}`;
}
