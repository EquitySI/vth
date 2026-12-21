import { pluginKindOf, type CatalogItem } from "../../api/plugins";
import { EmptyState, Stack, Text, type Chip } from "../../design/primitives";
import type { ListFilters, TierFilter } from "./address";
import { displayId, KIND_LABEL } from "./model";
import { Cover } from "./parts/Pictures";

// The filters of the marketplace (PLG-30, the PLG-29 and UX-06 designs): the kinds, who stands behind it, what is
// installed, a search. The address is the view: a filter replaces the query, so a copied link brings the same list.
// An empty result names the filters that caused it with one button that clears them all.

const TIER_LABEL: Record<TierFilter, string> = { all: "All owners", official: "Official - EquitySI", community: "Community" };

/** The items the filters keep, in the catalog's order. The search reads the id, the title, the summary and the tags. */
export function filterCatalog(items: readonly CatalogItem[], filters: ListFilters): CatalogItem[] {
  const words = filters.q.trim().toLowerCase().split(/\s+/).filter((word) => word !== "");
  return items.filter((item) => {
    if (filters.kinds.length > 0 && !filters.kinds.includes(pluginKindOf(item))) {
      return false;
    }
    if (filters.tier !== "all" && item.tier !== filters.tier) {
      return false;
    }
    if (filters.installed && !item.installed) {
      return false;
    }
    const text = [item.id, displayId(item.id), item.title, item.summary ?? "", ...item.tags].join(" ").toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

/** The filters that are on, as chips: "Kind: Plugin", "Owner: Community", "Installed only", "Search: yahoo". */
export function chipsOf(filters: ListFilters): Chip[] {
  return [
    ...filters.kinds.map((kind) => ({ id: `kind:${kind}`, label: `Kind: ${KIND_LABEL[kind]}` })),
    ...(filters.tier === "all" ? [] : [{ id: "tier", label: `Owner: ${TIER_LABEL[filters.tier]}` }]),
    ...(filters.installed ? [{ id: "installed", label: "Installed only" }] : []),
    ...(filters.q.trim() === "" ? [] : [{ id: "q", label: `Search: ${filters.q.trim()}` }]),
  ];
}

export function without(filters: ListFilters, id: string): ListFilters {
  if (id.startsWith("kind:")) {
    return { ...filters, kinds: filters.kinds.filter((kind) => `kind:${kind}` !== id) };
  }
  switch (id) {
    case "tier":
      return { ...filters, tier: "all" };
    case "installed":
      return { ...filters, installed: false };
    default:
      return { ...filters, q: "" };
  }
}

/** What the list says when the filters keep nothing: which filters did it, and the button that takes them all off. */
export function NoMatch({ filters, onClear }: { filters: ListFilters; onClear: () => void }) {
  return (
    <EmptyState title="No entry matches these filters" icon="filter" headingLevel={2} action={{ label: "Clear filters", onPress: onClear, variant: "secondary" }}>
      <Stack gap={1}>
        <Text tone="muted">The filters that are on:</Text>
        {chipsOf(filters).map((chip) => (
          <Text key={chip.id}>{chip.label}</Text>
        ))}
      </Stack>
    </EmptyState>
  );
}

/** The cover of a row: the item's picture from the asset route, or its kind's icon when it has none. */
export const rowCover = (item: CatalogItem) => <Cover url={item.cover?.url ?? null} alt={item.cover?.alt || `The cover of ${item.title}`} size="row" />;
