// Where everything lives: the sidebar's sections (Home, Research, Live trading, Bots, Schedules). Each has its
// views; an address belongs to one view, so the sidebar can mark it and a detail marks its list. The views are not
// written here: each route of the app that has a `handle` (Spec 16 section 13.1) is one, in the place its `order`
// gives, so a package that adds a route adds its sidebar entry and its palette entry with it.

export type SectionId = "home" | "research" | "live" | "bots" | "schedules";

export const SECTION_IDS: readonly SectionId[] = ["home", "research", "live", "bots", "schedules"];

export const SECTION_LABELS: Record<SectionId, string> = {
  home: "Home",
  research: "Research",
  live: "Live trading",
  bots: "Bots",
  schedules: "Schedules",
};

/** What a route says of itself (Spec 16 section 13.1): the same in every package that adds a route. */
export interface ViewHandle {
  section: SectionId;
  view: string;
  label: string;
  /** The place of the view in the table of 13.1, counted from 1 in each section. */
  order: number;
}

export interface Place {
  id: string;
  label: string;
  address: string;
}

export interface Section {
  id: SectionId;
  label: string;
  /** Where the section opens: Home and Schedules, with one view each, open it. */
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
      .map((view) => ({ id: view.view, label: view.label, address: view.address }));
    return { id, label: SECTION_LABELS[id], address: own[0]?.address ?? "/", views: own };
  };
  return { home: make("home"), research: make("research"), live: make("live"), bots: make("bots"), schedules: make("schedules") };
}

export function pathOf(address: string): string {
  const at = address.indexOf("?");
  return at === -1 ? address : address.slice(0, at);
}

const under = (path: string, root: string): boolean => path === root || (root !== "/" && path.startsWith(`${root}/`));

/** The section and the view an address belongs to. The longest match wins, so /bots/schedules is Schedules
 * and not a bot of the Bots list. An address of no view is nobody's: Home, with nothing marked. */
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
