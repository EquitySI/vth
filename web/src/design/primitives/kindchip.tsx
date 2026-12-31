import { KIND_ICON, KIND_LABEL, knownKind, type CatalogKind } from "../contract/communityCatalog";
import type { MarketKind } from "../contract/marketplace";
import { Icon, isIconName } from "./icons";
import css from "./kindchip.module.css";

// What an entry of the community catalog is (PLG-29): a word and a shape, never colour alone. It sits beside the tier
// badge on every row and on the detail page. The words are those of the contract's one list of kinds. A kind that this page
// does not know has its own id as its word: outside text, shown as it is and never translated.

export interface KindChipProps {
  kind: CatalogKind;
}

export function KindChip({ kind }: KindChipProps) {
  const icon = KIND_ICON[kind];
  return (
    <span className={css.chip} data-kind={kind}>
      {isIconName(icon) ? <Icon name={icon} size={14} /> : null}
      <span>{KIND_LABEL[kind]}</span>
    </span>
  );
}

export interface KindFilterProps {
  /** The group's name, read by screen readers. */
  label: string;
  /** The kinds to offer, in chip order. */
  kinds: readonly CatalogKind[];
  /** The kinds that are on; none on means every kind. */
  selected: readonly CatalogKind[];
  /** How many items each kind holds, said beside its word. */
  counts?: Partial<Record<CatalogKind, number>> | undefined;
  onToggle: (kind: CatalogKind) => void;
}

/** The kinds as a row of toggle buttons: pick one or more. A kind that is on says so with a check as well as its fill. */
export function KindFilter({ label, kinds, selected, counts, onToggle }: KindFilterProps) {
  return (
    <div className={css.filter} role="group" aria-label={label}>
      {kinds.map((kind) => {
        const on = selected.includes(kind);
        const icon = on ? "check" : KIND_ICON[kind];
        const count = counts?.[kind];
        return (
          <button key={kind} type="button" className={css.toggle} aria-pressed={on} onClick={() => onToggle(kind)}>
            {isIconName(icon) ? <Icon name={icon} size={14} /> : null}
            <span>{KIND_LABEL[kind]}</span>
            {count === undefined ? null : <span className={css.count}>{count}</span>}
          </button>
        );
      })}
    </div>
  );
}

export interface ChipFilterOption {
  id: string;
  label: string;
  /** A name of this design's icon set; a chip that is on shows a check instead. */
  icon?: string | undefined;
  count?: number | undefined;
}

export interface ChipFilterProps {
  label: string;
  options: readonly ChipFilterOption[];
  /** The ids that are on; none on means all. */
  selected: readonly string[];
  onToggle: (id: string) => void;
}

/** Toggle chips for a few choices at once (the marketplace's kinds): a word and a shape, a check when on. */
export function ChipFilter({ label, options, selected, onToggle }: ChipFilterProps) {
  return (
    <div className={css.filter} role="group" aria-label={label}>
      {options.map((option) => {
        const on = selected.includes(option.id);
        const icon = on ? "check" : (option.icon ?? "");
        return (
          <button key={option.id} type="button" className={css.toggle} aria-pressed={on} onClick={() => onToggle(option.id)}>
            {isIconName(icon) ? <Icon name={icon} size={14} /> : null}
            <span>{option.label}</span>
            {option.count === undefined ? null : <span className={css.count}>{option.count}</span>}
          </button>
        );
      })}
    </div>
  );
}

export interface MarketKindChipProps {
  /** One of the kinds, or the id of a kind that this page does not know. */
  kind: string;
  /** A word after the kind: a page that adds a tab says "board". */
  note?: string | undefined;
}

/** A chip does not wrap: an id of a later vth that is longer is cut, and its title has all of it. */
const LONGEST_ID = 32;

/** The kind of a marketplace entry: a word and a shape. */
export function MarketKindChip({ kind, note }: MarketKindChipProps) {
  const known = knownKind(kind);
  return (
    <span className={css.chip} data-kind={known ?? "unknown"}>
      <Icon name={known === null ? "info" : KIND_ICON[known]} size={14} />
      {known === null ? (
        <span translate="no" dir="ltr" title={kind}>
          {kind.length > LONGEST_ID ? `${kind.slice(0, LONGEST_ID - 1)}\u2026` : kind}
        </span>
      ) : (
        <span>{KIND_LABEL[known]}</span>
      )}
      {note ? <span className={css.count}>{note}</span> : null}
    </span>
  );
}

export const marketKindOption = (kind: MarketKind, count?: number): ChipFilterOption => ({ id: kind, label: KIND_LABEL[kind], icon: KIND_ICON[kind], count });
