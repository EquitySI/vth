import { useRef, useState, type KeyboardEvent } from "react";
import css from "./gauges.module.css";
import { HintButton } from "./hint";

// Two small pictures of numbers that a plugin draws (PLG-05): bars side by side (cores, days) and a line with no axes
// inside a table cell. A value is never only a height or a colour: it is read out in words under the bars on hover and
// on focus, and the same words are the name of each bar for a screen reader and the keyboard.

export interface BarChartBar {
  key: string;
  /** The short name under the bar: "Dec 05", "0". */
  label: string;
  /** Null: the figure is unknown; the bar is an empty dashed outline, never a bar of height 0. */
  value: number | null;
  /** What the bar says in words; the readout shows it and a screen reader reads it. */
  text: string;
  /** The bar is new: it has a mark. */
  fresh?: boolean | undefined;
}

export interface BarChartProps {
  /** What the bars are, for screen readers and the group's name: "Cost by day". */
  label: string;
  bars: readonly BarChartBar[];
  /** The value of a full bar. */
  max: number;
  /** Pixels of the tallest bar. */
  height?: number | undefined;
  /** What the readout line says while no bar is pointed at or focused. */
  rest: string;
  /** Write the short name under every nth bar (the last one always): 8 cores 1, 64 cores 8. */
  labelEvery?: number | undefined;
  /** The bar pointed at before anyone points (the gallery). */
  defaultPicked?: number | undefined;
}

const clamp = (value: number, max: number) => Math.max(0, Math.min(1, max > 0 ? value / max : 0));

export function BarChart({ label, bars, max, height = 96, rest, labelEvery = 1, defaultPicked }: BarChartProps) {
  const [picked, setPicked] = useState<number | null>(defaultPicked ?? null);
  const [active, setActive] = useState(Math.max(0, bars.length - 1));
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const focused = Math.min(active, Math.max(0, bars.length - 1));
  const move = (event: KeyboardEvent) => {
    const last = bars.length - 1;
    const next =
      event.key === "ArrowRight" ? Math.min(last, focused + 1) : event.key === "ArrowLeft" ? Math.max(0, focused - 1) : event.key === "Home" ? 0 : event.key === "End" ? last : null;
    if (next === null) {
      return;
    }
    event.preventDefault();
    setActive(next);
    buttons.current[next]?.focus();
  };
  const reading = picked === null ? undefined : bars[picked];
  return (
    <div className={css.chart}>
      <div className={css.readout} aria-hidden="true">
        {reading ? reading.text : rest}
      </div>
      <div className={css.bars} role="group" aria-label={label} style={{ height: `${height}px` }}>
        {bars.map((bar, index) => (
          <button
            key={bar.key}
            ref={(element) => {
              buttons.current[index] = element;
            }}
            type="button"
            className={css.bar}
            data-fresh={bar.fresh || undefined}
            data-unknown={bar.value === null || undefined}
            aria-label={bar.text}
            tabIndex={index === focused ? 0 : -1}
            onKeyDown={move}
            onFocus={() => {
              setActive(index);
              setPicked(index);
            }}
            onBlur={() => setPicked(null)}
            onPointerEnter={() => setPicked(index)}
            onPointerLeave={() => setPicked(null)}
          >
            <span className={css.fill} style={{ height: bar.value === null ? undefined : `${Math.max(bar.value > 0 ? 2 : 0, clamp(bar.value, max) * 100)}%` }} />
          </button>
        ))}
      </div>
      <div className={css.names} aria-hidden="true">
        {bars.map((bar, index) => (
          <span key={bar.key} className={css.name}>
            {index % labelEvery === 0 || index === bars.length - 1 ? bar.label : ""}
          </span>
        ))}
      </div>
    </div>
  );
}

export interface MiniSparkProps {
  /** The accessible name of the line: "VCB, last 30 closes". */
  label: string;
  values: readonly number[];
  /** The words that tell the figures: shown on hover and focus, read after the name. */
  lines: readonly string[];
  tone?: "good" | "bad" | "muted" | undefined;
}

/** A line of a few dozen values in a table cell. The whole picture is one button: a pointer over it or the keyboard
 * focus on it says the low, the high and the last value in words. */
export function MiniSpark({ label, values, lines, tone = "muted" }: MiniSparkProps) {
  const low = Math.min(...values);
  const high = Math.max(...values);
  const span = high - low || 1;
  const last = Math.max(1, values.length - 1);
  const d = values.map((value, at) => `${at === 0 ? "M" : "L"}${((at / last) * 100).toFixed(2)} ${(100 - ((value - low) / span) * 84 - 8).toFixed(2)}`).join(" ");
  return (
    <span className={css.spark} data-tone={tone}>
      <svg className={css.sparkSvg} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path d={d} className={css.sparkLine} vectorEffect="non-scaling-stroke" />
      </svg>
      <HintButton label={label} lines={lines} className={css.sparkHit} />
    </span>
  );
}
