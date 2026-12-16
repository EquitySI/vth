import type { IconName } from "../../design/primitives";
import type { ViewTone } from "./types";

// The fixed tone list of a view (`ViewTone`) as the host draws it: a colour from the design's own tokens and a shape. A plugin sends the
// name, never a colour. `up` and `down` carry an arrow, `warn` and `info` their own icon, so the tone is never the only signal.

/** The host's value for a name the plugin sent: one of the table's own values, or `fallback` for any other name. A plugin's word
 *  never passes through: the renderer does not trust the tree it draws, even after the validator accepted it. */
export function pick<K extends PropertyKey, V>(table: Readonly<Record<K, V>>, name: unknown, fallback: V): V {
  return (typeof name === "string" || typeof name === "number") && Object.hasOwn(table, name) ? table[name as K] : fallback;
}

/** The tones of a view's text, as the view's own text styles name them. */
export type TextTone = "default" | "muted" | "accent" | "success" | "danger" | "warning" | "info";

export const TEXT_TONE: Readonly<Record<ViewTone, TextTone>> = {
  default: "default",
  muted: "muted",
  accent: "accent",
  up: "success",
  down: "danger",
  warn: "warning",
  info: "info",
};

/** The shape beside a text or a badge of this tone. */
export const TONE_ICON: Readonly<Record<ViewTone, IconName>> = {
  default: "circle",
  muted: "dot",
  accent: "sparkles",
  up: "arrowUp",
  down: "arrowDown",
  warn: "alert",
  info: "info",
};
