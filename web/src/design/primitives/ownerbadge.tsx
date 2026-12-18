import { Icon, type IconName } from "./icons";
import css from "./ownerbadge.module.css";

// Who stands behind a plugin or a package (PLG-25): a badge with three variants and the id as one line with its owner
// muted. The variant is a word and a shape, never colour alone: `Official - EquitySI` is a filled pill with a shield,
// `Community` an outlined pill with a person, `Built in` a square-cornered tag with a stack.

/** The three owners a badge tells apart; the same words the community catalog will use. */
export type OwnerBadgeTier = "official" | "community" | "built_in";

const TIER: Record<OwnerBadgeTier, { label: string; icon: IconName }> = {
  official: { label: "Official - EquitySI", icon: "shield" },
  community: { label: "Community", icon: "user" },
  built_in: { label: "Built in", icon: "layers" },
};

export interface OwnerBadgeProps {
  tier: OwnerBadgeTier;
}

export function OwnerBadge({ tier }: OwnerBadgeProps) {
  const { label, icon } = TIER[tier];
  return (
    <span className={css.badge} data-tier={tier}>
      <Icon name={icon} size={14} />
      <span>{label}</span>
    </span>
  );
}

export interface PluginIdProps {
  /** The owner part (`kimnt93`); null for a built-in source, which has none. */
  owner: string | null;
  /** The part after the owner (`dnse-data`). */
  name: string;
  /** The whole id on one line that never wraps: the sidebar and the title bar cut it with an ellipsis and keep the
   * full id as the title. The default wraps anywhere, for a table cell. */
  single?: boolean | undefined;
  /** What stands between the owner and the name: `/` (a plugin's own page), or `.` (the marketplace: `kimnt93.dnse_ohlcv_1d`). */
  joiner?: "/" | "." | undefined;
}

/** `kimnt93/dnse-data`: the owner muted, the name normal, in mono. The id is text, never translated. */
export function PluginId({ owner, name, single = false, joiner = "/" }: PluginIdProps) {
  const full = owner === null ? name : `${owner}${joiner}${name}`;
  return (
    <span className={css.id} data-single={single || undefined} title={single ? full : undefined} translate="no" dir="ltr">
      {owner === null ? null : <span className={css.owner}>{`${owner}${joiner}`}</span>}
      <span>{name}</span>
    </span>
  );
}
