import type { ReactNode } from "react";
import { Icon, type IconName } from "../../../design/primitives";
import type { TextTone } from "../tones";
import css from "./viewtext.module.css";

// The text, the badge and the grid of a plugin's view (PLG-49): the app's own Text, Badge and Grid with what a view needs besides
// (the accent tone, a badge cut to its room, a fixed number of columns). Every value here is the host's: a tone, a size and a column
// count are picked from the host's tables before they arrive, and the words are text nodes.

export interface ViewTextProps {
  children: string;
  tone: TextTone;
  size?: "sm" | undefined;
  weight?: "bold" | undefined;
  mono?: boolean | undefined;
}

export function ViewText({ children, tone, size, weight, mono = false }: ViewTextProps) {
  return (
    <span dir="auto" className={css.text} data-tone={tone} data-size={size} data-weight={weight} data-mono={mono || undefined}>
      {children}
    </span>
  );
}

export interface ViewBadgeProps {
  label: string;
  tone: TextTone;
  icon: IconName;
}

/** A short label of the plugin's, never wider than the room around it: a long one is cut with an ellipsis and the whole label is its
 *  title. */
export function ViewBadge({ label, tone, icon }: ViewBadgeProps) {
  return (
    <span className={css.badge} data-tone={tone} title={label}>
      <Icon name={icon} size={14} />
      <span dir="auto">{label}</span>
    </span>
  );
}

export interface ViewGridProps {
  /** Exactly this many equal columns, however wide the room. */
  columns: 1 | 2 | 3 | 4 | 5 | 6;
  gap: 1 | 2 | 3 | 4 | 5 | 6;
  children: ReactNode;
}

export function ViewGrid({ columns, gap, children }: ViewGridProps) {
  return (
    <div className={css.grid} data-columns={columns} data-gap={gap}>
      {children}
    </div>
  );
}
