import { Slider } from "./slider";
import css from "./numberfield.module.css";

// A number typed in a table cell or beside a slider: narrow, one line, its name is its label. It keeps what was
// typed, so a value outside the bounds stays on screen and is marked, instead of being pulled back.

export interface NumberFieldProps {
  /** The field's name for screen readers: "lookback from". */
  label: string;
  /** What was typed. */
  value: string;
  onChange: (value: string) => void;
  /** The value breaks a rule the screen says in words nearby. */
  invalid?: boolean | undefined;
  disabled?: boolean | undefined;
  /** Room for 4 digits (default) or 7. */
  width?: "sm" | "md" | undefined;
}

export function NumberField({ label, value, onChange, invalid, disabled, width = "sm" }: NumberFieldProps) {
  return (
    <input
      className={css.field}
      data-width={width}
      type="text"
      inputMode="decimal"
      autoComplete="off"
      spellCheck={false}
      aria-label={label}
      aria-invalid={invalid || undefined}
      value={value}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

export interface SliderFieldProps {
  /** The number's name; the slider is named by `sliderLabel`. */
  label: string;
  sliderLabel: string;
  /** What was typed or dragged. */
  value: string;
  min: number;
  max: number;
  step: number;
  onChange: (value: string) => void;
  invalid?: boolean | undefined;
  disabled?: boolean | undefined;
}

/** A slider and the same value as a number, kept in step: drag it or type it. */
export function SliderField({ label, sliderLabel, value, min, max, step, onChange, invalid, disabled }: SliderFieldProps) {
  const typed = Number(value);
  const shown = value.trim() === "" || Number.isNaN(typed) ? min : typed;
  return (
    <span className={css.pair}>
      <Slider label={sliderLabel} value={shown} min={min} max={max} step={step} disabled={disabled} onChange={(next) => onChange(String(next))} />
      <NumberField label={label} value={value} invalid={invalid} disabled={disabled} onChange={onChange} />
    </span>
  );
}
