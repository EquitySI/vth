import css from "./mark.module.css";

export interface MarkProps {
  /** One or two letters: a venue's or an account's initials. Never a logo. */
  text: string;
}

/** A neutral tile with initials: the mark of a venue or an account. Decorative: the name beside it says it. */
export function Mark({ text }: MarkProps) {
  return (
    <span className={css.mark} aria-hidden="true">
      {text.slice(0, 2)}
    </span>
  );
}
