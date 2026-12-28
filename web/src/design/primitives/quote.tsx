import type { ReactNode } from "react";
import css from "./quote.module.css";

export interface QuoteProps {
  children: ReactNode;
  /** Whose words they are: read after the quote. */
  by: string;
}

/** Words that are someone else's, set apart so a person judges them as they were written. */
export function Quote({ children, by }: QuoteProps) {
  return (
    <figure className={css.figure}>
      <blockquote className={css.quote} translate="no">{children}</blockquote>
      <figcaption className={css.by}>{by}</figcaption>
    </figure>
  );
}
