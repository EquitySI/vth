import { useId } from "react";
import css from "./slider.module.css";

// A value picked inside declared bounds by dragging or by the arrow keys. It is the native range input, so Home,
// End, Page Up, Page Down and the arrows already work and the browser says the value. The number beside it (a
// TextField) is the same value typed; the two are kept in step by the screen.

/** The thumb is 16 px (see slider.module.css): the filled part ends under its centre. */
const THUMB = 16;

export interface SliderProps {
  /** The slider's name for screen readers: "lookback value". */
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
  disabled?: boolean | undefined;
}

export function Slider({ label, value, min, max, step, onChange, disabled }: SliderProps) {
  const id = useId();
  const span = max - min;
  const share = span > 0 ? Math.max(0, Math.min(1, (value - min) / span)) : 0;
  return (
    <span className={css.slider} data-disabled={disabled || undefined}>
      <span className={css.track} aria-hidden="true" />
      <span className={css.fill} aria-hidden="true" style={{ width: `calc(${share} * (100% - ${THUMB}px) + ${THUMB / 2}px)` }} />
      <input
        id={id}
        className={css.range}
        type="range"
        aria-label={label}
        min={min}
        max={max}
        step={step}
        value={Math.max(min, Math.min(max, value))}
        disabled={disabled}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </span>
  );
}
