import css from "./meter.module.css";

// How much of a limit is used, as a bar with the same said in words under it (role meter: a measure, not the
// progress of a task).

export interface MeterProps {
  label: string;
  value: number;
  max: number;
  /** The measure in words: "302.9 of 500 MB". Drawn, and read as the bar's value. */
  text: string;
}

export function Meter({ label, value, max, text }: MeterProps) {
  const share = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
  return (
    <div className={css.meter}>
      <div
        className={css.track}
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={max}
        aria-valuenow={Math.max(0, Math.min(max, value))}
        aria-valuetext={text}
      >
        <span className={css.fill} style={{ width: `${share * 100}%` }} />
      </div>
      <span className={css.text}>{text}</span>
    </div>
  );
}
