import { knownKindOf, pluginKindOf, type CatalogItem, type PluginKind } from "../../api/plugins";
import { shownName, shownParts } from "../../design/contract/pluginIds";
import { Badge, Button, Checkbox, CopyCode, Icon, MarketCard, MarketCell, MarketGrid, Menu, Segmented, Stack, Text, ToolbarSearch, type MenuGroup } from "../../design/primitives";
import { isFiltered, marketAddress, MARKET_SORTS, NO_FILTERS, TIER_FILTERS, type ListFilters, type MarketSort, type PluginsAddress, type TierFilter } from "./address";
import { filterCatalog, NoMatch } from "./Catalog";
import { cliLine, familyOf, hasYanked, isBuiltIn, isClickable, isWithdrawn, KINDS, offeredKinds, primaryOf, releasedAt, statusOf, UNKNOWN_KIND, versionChoices } from "./model";
import { addsText } from "./news";
import { KindChip, KindFilter, OwnerBadge, PluginId, WithdrawnBadge } from "./parts/Badges";
import { Cover } from "./parts/Pictures";
import { Strip } from "./PluginList";
import type { PluginsContext } from "./Plugins";

// The marketplace (UX-06, UX-07e: `/plugins/marketplace`): every entry of the catalog as a card, three columns at 1440.
// A search, the source (all, official, community), the order, the result count, the kinds with their counts and
// Installed only; then the cards and a footer that pages 24 at a time. A card has one button (Install, Update or Open)
// split from its version menu; a press anywhere else opens its detail. A change opens the same review modal as the
// list, and the kinds that change after a pairing still ask for the terminal's code first.

export const PAGE_SIZE = 24;

const SOURCE_LABEL: Record<TierFilter, string> = { all: "All", official: "Official", community: "Community" };
const SORT_LABEL: Record<MarketSort, string> = { newest: "Newest", name: "Name", installed: "Installed first" };

/** When the latest version came out, as a number to sort by: an entry without a date is before all time. */
const releaseOf = (item: CatalogItem): number => Date.parse(releasedAt(item) ?? "") || Number.NEGATIVE_INFINITY;

/** The entries in the order asked for: by title, what is installed first, or the newest `latest` version first and then
 * the entries without a date. Entries that stand equal are by title. */
export function sortItems(items: readonly CatalogItem[], sort: MarketSort): CatalogItem[] {
  const byTitle = (a: CatalogItem, b: CatalogItem) => a.title.localeCompare(b.title, "en") || a.id.localeCompare(b.id, "en");
  const newer = (a: CatalogItem, b: CatalogItem) => (releaseOf(a) === releaseOf(b) ? 0 : releaseOf(b) - releaseOf(a));
  const first = { newest: newer, installed: (a: CatalogItem, b: CatalogItem) => Number(b.installed) - Number(a.installed), name: () => 0 }[sort];
  return [...items].sort((a, b) => first(a, b) || byTitle(a, b));
}

/** The orders the menu offers: Newest only when an entry has a date to sort by. */
export const sortsFor = (items: readonly CatalogItem[]): MarketSort[] => MARKET_SORTS.filter((sort) => sort !== "newest" || items.some((item) => releasedAt(item) !== null));

/** One page of `items` (from 1), and where it is: "Showing 25 to 48 of 300". A page past the end is the last one. */
export function pageOf<T>(items: readonly T[], page: number): { rows: T[]; page: number; pages: number; from: number; to: number; total: number } {
  const pages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const at = Math.min(Math.max(1, page), pages);
  const rows = items.slice((at - 1) * PAGE_SIZE, at * PAGE_SIZE);
  return { rows, page: at, pages, from: items.length === 0 ? 0 : (at - 1) * PAGE_SIZE + 1, to: (at - 1) * PAGE_SIZE + rows.length, total: items.length };
}

export interface MarketBodyProps {
  items: CatalogItem[];
  address: PluginsAddress;
  context: PluginsContext;
  /** The entries a new version came out for while the page was open: marked. */
  fresh?: readonly string[] | undefined;
  navigate: (address: string, options?: { replace?: boolean }) => void;
  onToggleYanked: () => void;
  onOpen: (item: CatalogItem) => void;
}

export function MarketBody({ items, address, context, fresh, navigate, onToggleYanked, onOpen }: MarketBodyProps) {
  const { filters } = address;
  const sorts = sortsFor(items);
  // An address that asks for an order the catalog cannot give shows the order by name.
  const sort = sorts.includes(address.sort) ? address.sort : "name";
  const kept = sortItems(filterCatalog(items, filters), sort);
  const page = pageOf(kept, address.pageNo);
  const go = (next: Partial<PluginsAddress>) => navigate(marketAddress({ ...address, change: null, ...next }), { replace: true });
  const set = (next: Partial<ListFilters>) => go({ filters: { ...filters, ...next }, pageNo: 1 });
  const anyKind = filterCatalog(items, { ...filters, kinds: [] });
  const counts = Object.fromEntries(KINDS.map((kind) => [kind, anyKind.filter((item) => pluginKindOf(item) === kind).length])) as Record<PluginKind, number>;
  const toggle = (kind: PluginKind) => set({ kinds: KINDS.filter((candidate) => (candidate === kind ? !filters.kinds.includes(kind) : filters.kinds.includes(candidate))) });
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={3} align="center" wrap>
        <ToolbarSearch label="Search the marketplace" placeholder="Search id, name or owner" value={filters.q} onChange={(q) => set({ q })} />
        <Segmented
          label="Source"
          size="sm"
          value={filters.tier}
          options={TIER_FILTERS.map((tier) => ({ value: tier, label: SOURCE_LABEL[tier] }))}
          onChange={(value) => set({ tier: TIER_FILTERS.find((tier) => tier === value) ?? "all" })}
        />
        <Menu
          label="Sort"
          text={`Sort: ${SORT_LABEL[sort]}`}
          icon="arrowDown"
          groups={[{ id: "sort", items: sorts.map((value) => ({ id: value, label: SORT_LABEL[value], checked: value === sort })) }]}
          onPick={(id) => go({ sort: MARKET_SORTS.find((value) => value === id) ?? "name", pageNo: 1 })}
        />
        <Text tone="muted" size="sm" announce>
          {isFiltered(filters) ? `${kept.length} of ${items.length}` : `${items.length} entries`}
        </Text>
      </Stack>
      <Stack direction="row" gap={4} align="center" wrap>
        <KindFilter label="Kind" kinds={offeredKinds(items, filters.kinds)} selected={filters.kinds} counts={counts} onToggle={toggle} />
        <Checkbox label="Installed only" checked={filters.installed} onChange={(installed) => set({ installed })} />
      </Stack>
      {kept.length === 0 ? (
        <NoMatch filters={filters} onClear={() => go({ filters: NO_FILTERS, pageNo: 1 })} />
      ) : (
        <Stack gap={3}>
          <MarketGrid label="Marketplace">
            {page.rows.map((item) => (
              <MarketCell key={item.id}>
                <EntryCard item={item} address={address} context={context} fresh={fresh} navigate={navigate} onToggleYanked={onToggleYanked} onOpen={onOpen} />
              </MarketCell>
            ))}
          </MarketGrid>
          {page.pages > 1 ? (
            <Stack direction="row" gap={3} align="center" justify="between" wrap>
              <Text tone="muted" size="sm">{`Showing ${page.from} to ${page.to} of ${page.total}`}</Text>
              <Stack direction="row" gap={2} align="center">
                <Text tone="muted" size="sm">{`Page ${page.page} of ${page.pages}`}</Text>
                <Button variant="ghost" size="sm" icon="chevronLeft" label="Previous" disabled={page.page <= 1} onPress={() => go({ pageNo: page.page - 1 })} />
                <Button variant="ghost" size="sm" label="Next" disabled={page.page >= page.pages} onPress={() => go({ pageNo: page.page + 1 })} />
              </Stack>
            </Stack>
          ) : null}
        </Stack>
      )}
    </Stack>
  );
}

type CardProps = Omit<MarketBodyProps, "items"> & { item: CatalogItem };

type ActionsProps = Omit<CardProps, "fresh">;

function EntryCard({ item, address, context, fresh, navigate, onToggleYanked, onOpen }: CardProps) {
  const job = context.jobs[item.id];
  const detail = marketAddress({ ...address, change: null, item: item.id, version: null });
  // A kind that does not change by click here: its command, on the card's whole width (the button column is narrow).
  // A kind that this page does not know has no command either: why, in its place.
  const known = knownKindOf(item) !== null;
  const line = known && !isBuiltIn(item) && !isClickable(context.offerOf(item)) ? cliLine(item, item.latest) : null;
  const text = addsText(item.kind);
  const adds = [
    text ? (
      <Stack key="adds" direction="row" gap={1} align="center">
        <Icon name="monitor" size={14} />
        <Text size="sm" tone="muted">
          {text}
        </Text>
      </Stack>
    ) : null,
    known ? null : (
      <Text key="unknown" size="sm">
        {UNKNOWN_KIND}
      </Text>
    ),
    line ? <CopyCode key="line" label={`Install command for ${shownName(item.id, item.tier)}`} value={line} wrap copied={context.copied === line} onCopy={() => context.onCopy(line)} /> : null,
  ].filter((part) => part !== null);
  return (
    <MarketCard
      tile={<Cover url={item.cover?.url ?? null} alt={item.cover?.alt || `The cover of ${item.title}`} size="row" />}
      title={item.title}
      id={
        <Text variant="mono" size="sm">
          <PluginId {...shownParts(item.id, item.tier)} />
        </Text>
      }
      badges={
        <>
          <OwnerBadge tier={item.tier} />
          <KindChip kind={pluginKindOf(item)} />
        </>
      }
      summary={item.summary}
      adds={adds.length > 0 ? <Stack gap={2}>{adds}</Stack> : undefined}
      status={<CardStatus item={item} broken={context.broken.has(item.id)} />}
      strip={job ? <Strip item={item} job={job} onChange={context.onChange} onDismissJob={context.onDismissJob} /> : undefined}
      action={job?.state === "running" ? null : <CardActions item={item} address={address} context={context} navigate={navigate} onToggleYanked={onToggleYanked} onOpen={onOpen} />}
      href={detail}
      onOpen={() => navigate(detail)}
      fresh={fresh?.includes(item.id)}
    />
  );
}

/** How the entry stands on this PC, in words and a shape. */
export function CardStatus({ item, broken }: { item: CatalogItem; broken: boolean }) {
  const status = statusOf(item);
  if (status === "built_in") {
    return <Badge label="Built in" tone="muted" icon="layers" />;
  }
  if (status === "not_installed") {
    return (
      <Stack direction="row" gap={1} align="center" wrap>
        <Text tone="muted" size="sm">
          Not installed
        </Text>
        {isWithdrawn(item) ? <WithdrawnBadge /> : null}
      </Stack>
    );
  }
  return (
    <Stack direction="row" gap={1} align="center" wrap>
      <Text size="sm">{`Installed ${item.current ?? ""}`}</Text>
      {item.included ? <Badge label="Included" tone="muted" quiet /> : null}
      {broken ? <Badge label="Does not load" tone="danger" icon="alert" /> : null}
      {status === "update" ? <Badge label="Update available" tone="info" icon="arrowUp" /> : null}
      {status === "pinned" ? <Badge label={`Pinned (at ${item.current ?? ""})`} tone="default" icon="pin" /> : null}
      {status === "yanked" ? <WithdrawnBadge /> : null}
    </Stack>
  );
}

const SHOW_YANKED = "show-yanked";

/** The one button and the version menu beside it. Open goes to a JS plugin's own tab, or to the detail of what is
 * installed. A kind that does not change by click here shows its command to copy instead. */
export function CardActions({ item, address, context, navigate, onToggleYanked, onOpen }: ActionsProps) {
  if (isBuiltIn(item)) {
    return (
      <Text size="sm" tone="muted">
        Part of vth
      </Text>
    );
  }
  if (!isClickable(context.offerOf(item))) {
    // Its command is on the card, above (EntryCard).
    return null;
  }
  const name = shownName(item.id, item.tier);
  const primary = primaryOf(item);
  const choices = versionChoices(item, address.yanked);
  const groups: MenuGroup[] = [
    {
      id: "versions",
      items: choices.map((choice) => ({
        id: choice.version,
        label: choice.version,
        hint: choice.hint ?? undefined,
        struck: choice.yanked,
        checked: choice.action === null ? true : undefined,
        disabled: choice.action === null,
        detail: choice.action === "use" ? "No download" : undefined,
      })),
    },
    ...(hasYanked(item) ? [{ id: "options", items: [{ id: SHOW_YANKED, label: "Show yanked", checked: address.yanked }] }] : []),
  ];
  const open = () => (familyOf(item.kind) === "js" ? onOpen(item) : navigate(marketAddress({ ...address, change: null, item: item.id, version: null })));
  return (
    <>
      {primary ? (
        <Button
          variant={primary.tone}
          size="sm"
          label={primary.action === "update" ? "Update" : primary.label}
          context={name}
          disabled={primary.off !== null}
          onPress={() => context.onChange(primary.action, item, primary.version)}
        />
      ) : (
        <Button variant="secondary" size="sm" label="Open" context={name} onPress={open} />
      )}
      <Menu
        label={`Version of ${name}`}
        iconOnly
        icon="chevronDown"
        look="button"
        align="end"
        groups={groups}
        onPick={(id) => {
          if (id === SHOW_YANKED) {
            onToggleYanked();
            return;
          }
          const choice = choices.find((candidate) => candidate.version === id);
          if (choice?.action) {
            context.onChange(choice.action, item, choice.version);
          }
        }}
      />
    </>
  );
}
