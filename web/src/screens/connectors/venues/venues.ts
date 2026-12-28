import type { ConnectorVenue, MissingPlugin, VenueKind, VenueReadiness, VenueSource } from "./api";

// What the venues list holds besides its data: the search, the filters and the sort. Pure, so the list is tested without
// a screen.

export type VenueSortKey = "name" | "kind" | "accounts" | "status";

export interface VenuesUi {
  query: string;
  source: VenueSource[];
  status: VenueReadiness[];
  kind: VenueKind[];
  sort: { key: VenueSortKey; asc: boolean };
}

export const initialVenuesUi: VenuesUi = { query: "", source: [], status: [], kind: [], sort: { key: "name", asc: true } };

export const KIND_WORD: Record<VenueKind, string> = {
  stock: "Stocks",
  crypto_spot: "Crypto spot",
  test: "Test (no network, no money)",
  unknown: "Not known",
};

export const STATUS_WORD: Record<VenueReadiness, string> = {
  ready: "Ready",
  not_installed: "Package not installed",
  needs_setup: "Needs setup",
  not_loaded: "Could not be loaded",
};

export const SOURCE_WORD: Record<VenueSource, string> = { official: "Official", community: "Community" };

/** The first plugin of the venue that can be installed now; null when there is none. */
export const firstMissing = (venue: ConnectorVenue): MissingPlugin | null => venue.missing.find((item) => item.listed) ?? null;

/** A plugin of the venue is missing and the catalog lists none of them yet: there is no install to offer. */
export const notInCatalog = (venue: ConnectorVenue): boolean => venue.missing.length > 0 && firstMissing(venue) === null;

const STATUS_ORDER: Record<VenueReadiness, number> = { ready: 0, needs_setup: 1, not_installed: 2, not_loaded: 3 };
const KIND_ORDER: Record<VenueKind, number> = { stock: 0, crypto_spot: 1, test: 2, unknown: 3 };

/** Below the venues: the bundled test connectors, then the plugins that could not be loaded. */
const LAST: Record<VenueKind, number> = { stock: 0, crypto_spot: 0, test: 1, unknown: 2 };

const same = <T extends string>(wanted: readonly T[], value: T) => wanted.length === 0 || wanted.includes(value);

/** The venues the search and the filters keep, in the order asked for: a tie keeps the server's order, so the order is
 * stable. The bundled test connectors stay last unless a column is sorted. */
export function visibleVenues(venues: readonly ConnectorVenue[], ui: VenuesUi): ConnectorVenue[] {
  const query = ui.query.trim().toLowerCase();
  const kept = venues.filter(
    (venue) =>
      (query === "" || venue.name.toLowerCase().includes(query) || venue.id.toLowerCase().includes(query) || (venue.plugin ?? "").toLowerCase().includes(query)) &&
      same(ui.source, venue.source) &&
      same(ui.status, venue.readiness) &&
      same(ui.kind, venue.kind),
  );
  const sign = ui.sort.asc ? 1 : -1;
  const byName = (a: ConnectorVenue, b: ConnectorVenue) => a.name.localeCompare(b.name);
  return kept.sort((a, b) => {
    switch (ui.sort.key) {
      case "accounts":
        return sign * (a.accounts - b.accounts) || byName(a, b);
      case "status":
        return sign * (STATUS_ORDER[a.readiness] - STATUS_ORDER[b.readiness]) || byName(a, b);
      case "kind":
        return sign * (KIND_ORDER[a.kind] - KIND_ORDER[b.kind]) || byName(a, b);
      case "name":
        return LAST[a.kind] - LAST[b.kind] || sign * byName(a, b);
    }
  });
}

/** Pressing a header: the same column turns the order over, another starts ascending (the count, descending). */
export function sortedBy(ui: VenuesUi, key: VenueSortKey): VenuesUi {
  return { ...ui, sort: ui.sort.key === key ? { key, asc: !ui.sort.asc } : { key, asc: key !== "accounts" } };
}

/** A venue that changed while the page was open: said in words above the list, and its row is tinted. */
export interface VenueChange {
  id: string;
  name: string;
  readiness: VenueReadiness;
  /** Its package was installed: a connection can be added now. */
  installed: boolean;
}

/** What two reads of the venues say changed: another status of a venue both have. */
export function changesOf(before: readonly ConnectorVenue[], after: readonly ConnectorVenue[]): VenueChange[] {
  const was = new Map(before.map((venue) => [venue.id, venue]));
  return after.flatMap((venue) => {
    const old = was.get(venue.id);
    return old && old.readiness !== venue.readiness
      ? [{ id: venue.id, name: venue.name, readiness: venue.readiness, installed: old.connectors.length === 0 && venue.connectors.length > 0 }]
      : [];
  });
}
