import { useId, useState } from "react";
import css from "./secret.module.css";
import { Icon } from "./icons";

export interface SecretFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string | undefined;
  error?: string | undefined;
  disabled?: boolean | undefined;
  placeholder?: string | undefined;
}

/** A field for a secret: what is typed shows as dots until the eye is pressed, and the browser is told not to remember it. */
export function SecretField({ label, value, onChange, hint, error, disabled, placeholder }: SecretFieldProps) {
  const id = useId();
  const [shown, setShown] = useState(false);
  const describedBy = [error ? `${id}-error` : null, hint ? `${id}-hint` : null].filter(Boolean).join(" ");
  return (
    <div className={css.field}>
      <label className={css.label} htmlFor={id}>
        {label}
      </label>
      <span className={css.input} data-invalid={Boolean(error) || undefined} data-disabled={disabled || undefined}>
        <Icon name="lock" size={16} />
        <input
          id={id}
          className={css.control}
          type={shown ? "text" : "password"}
          value={value}
          placeholder={placeholder}
          disabled={disabled}
          autoComplete="new-password"
          spellCheck={false}
          aria-invalid={Boolean(error) || undefined}
          aria-describedby={describedBy || undefined}
          onChange={(event) => onChange(event.target.value)}
        />
        <button
          type="button"
          className={css.reveal}
          aria-label={shown ? "Hide the secret" : "Show the secret"}
          aria-pressed={shown}
          disabled={disabled}
          onClick={() => setShown((was) => !was)}
        >
          <Icon name={shown ? "eyeOff" : "eye"} size={16} />
        </button>
      </span>
      {error ? (
        <span id={`${id}-error`} className={css.error}>
          <Icon name="alert" size={14} />
          <span>{error}</span>
        </span>
      ) : null}
      {hint ? (
        <span id={`${id}-hint`} className={css.hint}>
          {hint}
        </span>
      ) : null}
    </div>
  );
}
