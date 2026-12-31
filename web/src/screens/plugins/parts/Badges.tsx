import type { CatalogKind, PluginKind } from "../../../api/plugins";
import { Badge, ChipFilter, MarketKindChip, marketKindOption } from "../../../design/primitives";
import { shownKind } from "../model";

// Who stands behind an item and what it is (PLG-25, PLG-29 design): the tier badge, the id with its owner muted and the
// kind chip are the design's primitives. Here a kind of the catalog becomes the kind the design names. The tier
// comes from the server (`official` exactly for the owner `equitysi`), never from what an author wrote.

export { OwnerBadge, PluginId } from "../../../design/primitives";

/** The kind; a catalog kind under its version 1 name is shown as the kind it is (`js` as Page), an unknown one by its id. */
export function KindChip({ kind }: { kind: PluginKind | CatalogKind }) {
  return <MarketKindChip kind={shownKind(kind)} />;
}

/** The author withdrew the version that is installed, or the one that an install takes. */
export const WithdrawnBadge = () => <Badge label="Withdrawn" tone="warning" icon="alert" />;

export interface KindFilterProps {
  label: string;
  kinds: readonly PluginKind[];
  /** None on means every kind. */
  selected: readonly PluginKind[];
  counts?: Partial<Record<PluginKind, number>> | undefined;
  onToggle: (kind: PluginKind) => void;
}

/** The kinds as a row of toggle buttons: a kind that is on says so with a check as well as its fill. */
export function KindFilter({ label, kinds, selected, counts, onToggle }: KindFilterProps) {
  return <ChipFilter label={label} options={kinds.map((kind) => marketKindOption(kind, counts?.[kind]))} selected={selected} onToggle={(id) => onToggle(id as PluginKind)} />;
}
