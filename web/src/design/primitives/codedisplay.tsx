import css from "./codedisplay.module.css";

export interface CodeDisplayProps {
  /** What the code is for, read before the code: "Pairing code". */
  label: string;
  /** The characters, grouped as they are typed: ABCD-EFGH. */
  value: string;
}

/** A short code a person reads off one screen and types on another: large, monospaced, spaced out, and
 * selected whole by a double tap. */
export function CodeDisplay({ label, value }: CodeDisplayProps) {
  return (
    <div className={css.box}>
      <span className={css.label}>{label}</span>
      <span className={css.value} dir="ltr" translate="no">
        {value}
      </span>
    </div>
  );
}
