import { useId } from "react";
import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./textarea.module.css";

export interface TextAreaProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** Visible lines before the field scrolls; default 8. */
  rows?: number | undefined;
  placeholder?: string | undefined;
  hint?: string | undefined;
  error?: string | undefined;
  /** Monospaced text: a profile file, a prompt, a command. */
  mono?: boolean | undefined;
  disabled?: boolean | undefined;
  readOnly?: boolean | undefined;
  maxLength?: number | undefined;
  /** A line under the field, at its end: how much of the limit the text uses. */
  counter?: string | undefined;
}

/** A field for text of several lines. The text is kept as typed: no trimming, no wrapping marks. */
export function TextArea({ label, value, onChange, rows = 8, placeholder, hint, error, mono, disabled, readOnly, maxLength, counter }: TextAreaProps) {
  const id = useId();
  const { platform } = useDevice();
  const describedBy = [error ? `${id}-error` : null, hint ? `${id}-hint` : null].filter(Boolean).join(" ");
  return (
    <div className={css.field}>
      <label className={css.label} htmlFor={id}>
        {label}
      </label>
      <textarea
        id={id}
        className={css.area}
        data-mono={mono || undefined}
        data-invalid={Boolean(error) || undefined}
        data-touch={platform === "app" || undefined}
        rows={rows}
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        readOnly={readOnly}
        maxLength={maxLength}
        spellCheck={false}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy || undefined}
        onChange={(event) => onChange(event.target.value)}
      />
      {error ? (
        <span id={`${id}-error`} className={css.error}>
          <Icon name="alert" size={14} />
          <span>{error}</span>
        </span>
      ) : null}
      {hint || counter ? (
        <span className={css.footer}>
          {hint ? (
            <span id={`${id}-hint`} className={css.hint}>
              {hint}
            </span>
          ) : (
            <span />
          )}
          {counter ? <span className={css.counter}>{counter}</span> : null}
        </span>
      ) : null}
    </div>
  );
}
