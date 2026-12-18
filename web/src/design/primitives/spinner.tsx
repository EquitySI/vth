import { useT } from "../../i18n";
import css from "./spinner.module.css";

// The one spinner (docs/loading.md): a control, a row or an area that waits for its answer shows this and nothing else.
// It is a ring in the colour of its place. Under reduced motion it stops turning and stays a ring that is not closed; add
// `words` where there is room, and "Working" shows beside it.

export interface SpinnerProps {
  size?: "sm" | "md" | undefined;
  /** What is working ("Updating the runs"): the spinner then speaks on its own, as a polite status. Leave it out inside a
   * control that already says it is busy (`aria-busy`), and the spinner is only a drawing. */
  label?: string | undefined;
  /** Show the word "Working" beside the ring. */
  words?: boolean | undefined;
  /** Draw it not turning, as reduced motion does (the gallery). */
  still?: boolean | undefined;
}

export function Spinner({ size = "md", label, words = false, still = false }: SpinnerProps) {
  const t = useT();
  return (
    <span
      className={css.spinner}
      data-size={size}
      data-still={still || undefined}
      {...(label ? { role: "status", "aria-label": label } : { "aria-hidden": true })}
    >
      <span className={css.ring} />
      {words ? <span className={css.words}>{t("Working")}</span> : null}
    </span>
  );
}
