import { Fragment, type ReactNode } from "react";

/**
 * Inline markup of a translated string: `**bold**` and `` `code` `` (see `rich` in `lib/i18n.tsx` for code alone).
 * The same markers sit in every language, so a translation keeps its emphasis.
 */
export function markup(text: string): ReactNode {
  return text.split("**").map((chunk, i) => {
    const inner = chunk.split("`").map((part, j) => (j % 2 === 1 ? <code key={j}>{part}</code> : <Fragment key={j}>{part}</Fragment>));
    return i % 2 === 1 ? <b key={i} className="text-fg">{inner}</b> : <Fragment key={i}>{inner}</Fragment>;
  });
}
