import { PROVIDER_INITIALS, PROVIDER_IDS, initialsOf, providerOf } from "../contract/providers";
import css from "./harnessbadge.module.css";

// The badge of a harness (UX-07 E1): a rounded square with the harness's initials on a tint of its own hue, one hue for
// each of the nine, light and dark; any other harness has the neutral tint and its first two letters. The marks are our own (initials, not any maker's logo). It stands beside the name, so
// it is hidden from a screen reader by default; give `label` when it stands alone.

export interface HarnessBadgeProps {
  /** A harness as the PC names it: `agy`, `claude`, or one a plugin brings. */
  harness: string;
  size?: 16 | 20 | 24 | undefined;
  /** The badge stands alone: it is read as this. Left out, the name beside it is what is read. */
  label?: string | undefined;
}

export function HarnessBadge({ harness, size = 20, label }: HarnessBadgeProps) {
  const id = providerOf(harness);
  // The initials are drawn by the style from `data-initials`, not written as text: a button that holds a badge is named
  // by its label and value, and text of the badge would be a visible word its name does not say.
  return (
    <span
      className={css.badge}
      data-harness={id ?? "none"}
      data-size={size}
      data-initials={id ? PROVIDER_INITIALS[id] : initialsOf(harness)}
      translate="no"
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
    />
  );
}

/** The nine badges side by side: the design's reference sheet. */
export function HarnessBadgeSheet() {
  return (
    <ul className={css.sheet} aria-label="Harness badges">
      {PROVIDER_IDS.map((id) => (
        <li key={id} className={css.sample}>
          <HarnessBadge harness={id} size={24} />
          <HarnessBadge harness={id} size={20} />
          <HarnessBadge harness={id} size={16} />
          <span>{id}</span>
        </li>
      ))}
    </ul>
  );
}
