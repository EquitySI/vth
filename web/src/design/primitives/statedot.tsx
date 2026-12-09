import css from "./statedot.module.css";

export interface StateDotProps {
  /** What the dot says, read out and shown on hover: "In memory". */
  label: string;
}

/** A small dot beside a figure that marks one state of it. The screen says what it means near the table. */
export function StateDot({ label }: StateDotProps) {
  return (
    <span className={css.wrap} title={label}>
      <span className={css.dot} aria-hidden="true" />
      <span className={css.label}>{label}</span>
    </span>
  );
}
