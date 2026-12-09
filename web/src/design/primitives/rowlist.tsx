import type { ReactNode } from "react";
import css from "./rowlist.module.css";

export interface RowItem {
  id: string;
  /** The row's name: an account, a job, a market. */
  primary: ReactNode;
  /** A line under it. */
  secondary?: ReactNode | undefined;
  /** At the end of the row, after the name: badges and values. It wraps under the name on a narrow row. */
  trailing?: ReactNode | undefined;
  /** The row opens something: the whole row is one button. Its name is the row's own text, then `openLabel`
   * read after it, so the name always contains what is drawn (WCAG 2.5.3). */
  onPress?: (() => void) | undefined;
  openLabel?: string | undefined;
  /** A control of its own under the row (a Halt button): it sits outside the row's button, so a row that opens
   * something can still carry an action that does not open it, and the two targets never touch. */
  action?: ReactNode | undefined;
  /** Where the action sits: under the row (the default, a button with its own line), or at its end, for a
   * dense list where the row has room. */
  actionAt?: "below" | "end" | undefined;
  /** A block under the row across its whole width (a metrics line), outside the row's button. */
  below?: ReactNode | undefined;
}

export interface RowListProps {
  /** The list's name for screen readers. */
  label: string;
  items: readonly RowItem[];
}

/** A list of short rows for a narrow card, where a table would turn into cards: a name, a line under it
 * and the status at the end. */
export function RowList({ label, items }: RowListProps) {
  return (
    <ul className={css.list} aria-label={label}>
      {items.map((item) => {
        const content = (
          <>
            <span className={css.main}>
              <span className={css.primary}>{item.primary}</span>
              {item.secondary ? <span className={css.secondary}>{item.secondary}</span> : null}
            </span>
            {item.trailing ? <span className={css.trailing}>{item.trailing}</span> : null}
          </>
        );
        return (
          <li key={item.id} className={css.item} data-action={item.action ? (item.actionAt ?? "below") : undefined}>
            {item.onPress ? (
              <button type="button" className={css.row} onClick={item.onPress}>
                {content}
                {item.openLabel ? <span className={css.hint}>{`. ${item.openLabel}`}</span> : null}
              </button>
            ) : (
              <span className={css.row}>{content}</span>
            )}
            {item.action ? <span className={css.action}>{item.action}</span> : null}
            {item.below ? <div className={css.below}>{item.below}</div> : null}
          </li>
        );
      })}
    </ul>
  );
}
