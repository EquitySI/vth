import { CATALOG_KINDS, type CatalogItem, type CatalogKind } from "../../api/plugins";
import { Checkbox, EmptyState, FilterChips, SearchField, Segmented, Stack, Text, type Chip } from "../../design/primitives";
import { isFiltered, NO_FILTERS, TIER_FILTERS, type ListFilters, type TierFilter } from "./address";
import { displayId, KIND_LABEL } from "./model";
import { KindFilter } from "./parts/Badges";
import { Cover } from "./parts/Pictures";

// The community catalog on the All tab (PLG-30, the PLG-29 design): the filters (the kinds, who stands behind it,
// what is installed, a search), a cover per row, and a press on a title that opens its detail. The address is the
// view: a filter replaces the query, so a copied link brings the same list. A filter that is on is a chip that takes
// itself off, and an empty result names the filters that caused it with one button that clears them all.

const TIER_LABEL: Record<TierFilter, string> = { all: "All owners", official: "Official - EquitySI", community: "Community" };

/** The items the filters keep, in the catalog's order. The search reads the id, the title, the summary and the tags. */
export function filterCatalog(items: readonly CatalogItem[], filters: ListFilters): CatalogItem[] {
  const words = filters.q.trim().toLowerCase().split(/\s+/).filter((word) => word !== "");
  return items.filter((item) => {
    if (filters.kinds.length > 0 && !filters.kinds.includes(item.kind)) {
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

export interface FiltersProps {
  filters: ListFilters;
  counts: Record<CatalogKind, number>;
  shown: number;
  total: number;
  onChange: (next: ListFilters) => void;
}

export function Filters({ filters, counts, shown, total, onChange }: FiltersProps) {
  const toggle = (kind: CatalogKind) =>
    onChange({ ...filters, kinds: CATALOG_KINDS.filter((candidate) => (candidate === kind ? !filters.kinds.includes(kind) : filters.kinds.includes(candidate))) });
  const chips = chipsOf(filters);
  return (
    <Stack gap={3}>
      <KindFilter label="Kind" kinds={CATALOG_KINDS} selected={filters.kinds} counts={counts} onToggle={toggle} />
      <Stack direction="row" gap={4} align="center" wrap>
        <Segmented
          label="Owner"
          size="sm"
          value={filters.tier}
          options={TIER_FILTERS.map((tier) => ({ value: tier, label: TIER_LABEL[tier] }))}
          onChange={(value) => onChange({ ...filters, tier: TIER_FILTERS.find((tier) => tier === value) ?? "all" })}
        />
        <Checkbox label="Installed only" checked={filters.installed} onChange={(installed) => onChange({ ...filters, installed })} />
        <SearchField label="Search the catalog" value={filters.q} onChange={(q) => onChange({ ...filters, q })} />
        <Text tone="muted" size="sm" announce>
          {isFiltered(filters) ? `${shown} of ${total}` : `${total} entries`}
        </Text>
      </Stack>
      {chips.length > 0 ? <FilterChips label="Filters that are on" chips={chips} onRemove={(id) => onChange(without(filters, id))} onClear={() => onChange(NO_FILTERS)} /> : null}
    </Stack>
  );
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

/** The All tab's filter for the Plugins screen: the items the filters keep, and the bar above the list. */
export function catalogFilter(filters: ListFilters, onChange: (next: ListFilters) => void) {
  return (items: CatalogItem[]) => {
    const kept = filterCatalog(items, filters);
    const counts = Object.fromEntries(CATALOG_KINDS.map((kind) => [kind, items.filter((item) => item.kind === kind).length])) as Record<CatalogKind, number>;
    return {
      items: kept,
      bar: (
        <Stack gap={3}>
          <Filters filters={filters} counts={counts} shown={kept.length} total={items.length} onChange={onChange} />
          {kept.length === 0 && items.length > 0 ? <NoMatch filters={filters} onClear={() => onChange(NO_FILTERS)} /> : null}
        </Stack>
      ),
    };
  };
}

/** The cover of a row: the item's picture from the asset route, or its kind's icon when it has none. */
export const rowCover = (item: CatalogItem) => <Cover url={item.cover?.url ?? null} alt={item.cover?.alt || `The cover of ${item.title}`} size="row" />;
