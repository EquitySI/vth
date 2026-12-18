import css from "./paramchips.module.css";

// The parameters of a row as small `name=value` chips on one line: the first few, and "+n" for the rest, with the
// whole list said on hover. Never wraps, so the row stays one line.

export interface ParamChipsProps {
  /** One `name=value` text each. */
  items: readonly string[];
  /** How many chips are drawn before "+n". */
  cap?: number | undefined;
  /** Said when there are none. */
  none?: string | undefined;
}

export function ParamChips({ items, cap = 3, none = "-" }: ParamChipsProps) {
  if (items.length === 0) {
    return <span className={css.none}>{none}</span>;
  }
  const shown = items.slice(0, cap);
  const more = items.length - shown.length;
  return (
    <span className={css.chips} title={items.join(", ")}>
      {shown.map((item) => (
        <span key={item} className={css.chip} translate="no">
          {item}
        </span>
      ))}
      {more > 0 ? <span className={css.more}>{`+${more}`}</span> : null}
    </span>
  );
}
