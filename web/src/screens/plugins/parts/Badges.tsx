import type { CatalogKind, CatalogTier, PluginKind } from "../../../api/plugins";
import { Icon, type IconName } from "../../../design/primitives";
import { KIND_ICON, KIND_LABEL, shownKind } from "../model";
import kindCss from "./kindchip.module.css";
import css from "./ownerbadge.module.css";

// Who stands behind an item and what it is (PLG-25, PLG-29 design): the tier badge and the kind chip, each a word and a
// shape, never colour alone, and the id with its owner muted. The tier comes from the server (`official` exactly for
// the owner `equitysi`), never from what an author wrote.

const TIER: Record<CatalogTier, { label: string; icon: IconName }> = {
  official: { label: "Official - EquitySI", icon: "shield" },
  community: { label: "Community", icon: "user" },
};

export function OwnerBadge({ tier }: { tier: CatalogTier }) {
  const { label, icon } = TIER[tier];
  return (
    <span className={css.badge} data-tier={tier}>
      <Icon name={icon} size={14} />
      <span>{label}</span>
    </span>
  );
}

/** `kimnt93/dnse-data`: the owner muted, the name normal, in mono. The id is data, never translated. */
export function PluginId({ owner, name }: { owner: string | null; name: string }) {
  return (
    <span className={css.id} translate="no" dir="ltr">
      {owner === null ? null : <span className={css.owner}>{`${owner}/`}</span>}
      <span>{name}</span>
    </span>
  );
}

/** One of the five kinds; a catalog kind under its version 1 name is shown as the kind it is (`js` as Page). */
export function KindChip({ kind }: { kind: PluginKind | CatalogKind }) {
  const shown = shownKind(kind);
  return (
    <span className={kindCss.chip} data-kind={shown}>
      <Icon name={KIND_ICON[shown]} size={14} />
      <span>{KIND_LABEL[shown]}</span>
    </span>
  );
}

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
  return (
    <div className={kindCss.filter} role="group" aria-label={label}>
      {kinds.map((kind) => {
        const on = selected.includes(kind);
        const count = counts?.[kind];
        return (
          <button key={kind} type="button" className={kindCss.toggle} aria-pressed={on} onClick={() => onToggle(kind)}>
            <Icon name={on ? "check" : KIND_ICON[kind]} size={14} />
            <span>{KIND_LABEL[kind]}</span>
            {count === undefined ? null : <span className={kindCss.count}>{count}</span>}
          </button>
        );
      })}
    </div>
  );
}
