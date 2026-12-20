import { useId, useState, type MouseEvent, type ReactNode } from "react";
import { useT } from "../../i18n";
import { useDevice } from "./device";
import css from "./controls.module.css";
import { Icon, type IconName } from "./icons";
import { useBusy, useSlowTitle, type BusyKind } from "./busy";
import { HintButton } from "./hint";
import { useMainBlocked, useOnRemote } from "./mainlink";
import { Spinner } from "./spinner";

export interface ButtonProps {
  label: string;
  /** onPress, not onClick: the same name as React Native's Pressable. A promise it returns keeps the button busy
   * until it settles. */
  onPress: () => unknown;
  variant?: "primary" | "secondary" | "ghost" | "danger" | "link" | undefined;
  size?: "md" | "sm" | undefined;
  icon?: IconName | undefined;
  /** Show only the icon; the label stays as its accessible name. */
  iconOnly?: boolean | undefined;
  disabled?: boolean | undefined;
  /** The action runs: a spinner shows on the button, it takes no second press and it keeps its width. A label
   * that gets longer while it runs ("Stop" to "Stopping...") is the name read out; the words on it stay. */
  busy?: boolean | undefined;
  /** A toggle: whether it is on. */
  pressed?: boolean | undefined;
  /** A menu or a dialog opens from it. */
  popup?: "menu" | "dialog" | undefined;
  /** What the wait is called while the press waits: Loading (read), Saving (write) or Working (a long job, the default). */
  kind?: BusyKind | undefined;
  fill?: boolean | undefined;
  /** What the action is about, for a screen reader when the label alone would repeat down a list:
   * the name read out is "<label> <context>". The visible text stays the label. */
  context?: string | undefined;
  /** The action needs the main to answer (UX-10 W4): off, with the reason on hover and focus, while the main does not
   * answer. Left out, primary and danger buttons need it; false keeps a button on (a link, a reload). */
  needsMain?: boolean | undefined;
  /** The main refuses this action from a remote (a laptop or a paired desktop app): not drawn there. */
  mainOnly?: boolean | undefined;
}

export function Button({
  label,
  onPress,
  variant = "primary",
  size = "md",
  icon,
  iconOnly = false,
  disabled = false,
  busy = false,
  pressed,
  popup,
  kind = "long",
  fill = false,
  context,
  needsMain,
  mainOnly = false,
}: ButtonProps) {
  const { platform } = useDevice();
  const t = useT();
  const blockedWhy = useMainBlocked();
  const remote = useOnRemote();
  const blocked = blockedWhy !== null && (needsMain ?? (variant === "primary" || variant === "danger"));
  // The button as it was pressed: what it keeps while the action runs.
  const [pressedAs, setPressedAs] = useState<{ label: string; width: number } | null>(null);
  const { busy: pending, slow, press: hold } = useBusy({ kind });
  const working = busy || pending;
  const title = useSlowTitle(working && slow);
  const held = working ? pressedAs : null;
  const longer = held !== null && t(label).length > t(held.label).length;
  const words = longer ? held.label : label;
  const bare = !icon && !iconOnly;
  const press = (event: MouseEvent<HTMLButtonElement>) => {
    if (working) {
      return;
    }
    setPressedAs({ label, width: event.currentTarget.getBoundingClientRect().width });
    hold(onPress);
  };
  if (mainOnly && remote) {
    return null;
  }
  if (blockedWhy !== null && blocked) {
    // Off with its reason: still in the tab order, so the keyboard reaches the reason; a press does nothing.
    return (
      <HintButton
        lines={[blockedWhy]}
        className={css.button}
        disabled
        attrs={{ "data-variant": variant, "data-size": size, "data-icon-only": iconOnly || undefined, "data-fill": fill || undefined, "data-bare": bare || undefined, "data-blocked": true }}
        label={context ? `${t(label)} ${t(context)}` : iconOnly ? label : undefined}
      >
        {icon ? <Icon name={icon} size={platform === "app" ? 16 : 14} /> : null}
        {iconOnly ? null : <span className={css.buttonLabel}>{label}</span>}
      </HintButton>
    );
  }
  return (
    <button
      type="button"
      className={css.button}
      data-variant={variant}
      data-size={size}
      data-icon-only={iconOnly || undefined}
      data-touch={platform === "app" || undefined}
      data-fill={fill || undefined}
      data-bare={bare || undefined}
      disabled={disabled}
      aria-busy={working || undefined}
      aria-disabled={working || undefined}
      aria-pressed={pressed}
      aria-haspopup={popup}
      title={title}
      aria-label={context ? `${t(label)} ${t(context)}` : iconOnly || longer ? label : undefined}
      style={held && held.width > 0 ? { minWidth: held.width } : undefined}
      onClick={press}
    >
      {working ? <Spinner size={size === "sm" || bare ? "sm" : "md"} /> : icon ? <Icon name={icon} size={platform === "app" ? 16 : 14} /> : null}
      {iconOnly ? null : <span className={css.buttonLabel}>{words}</span>}
    </button>
  );
}

interface FieldFrameProps {
  label: string;
  hint?: string | undefined;
  error?: string | undefined;
  compact?: boolean | undefined;
  children: (ids: { id: string; describedBy: string | undefined; invalid: boolean }) => ReactNode;
}

function Field({ label, hint, error, compact, children }: FieldFrameProps) {
  const id = useId();
  const { platform } = useDevice();
  const describedBy = [error ? `${id}-error` : null, hint ? `${id}-hint` : null].filter(Boolean).join(" ");
  return (
    <div className={css.field} data-compact={compact || undefined} data-touch={platform === "app" || undefined}>
      <label className={css.label} htmlFor={id}>
        {label}
      </label>
      {children({ id, describedBy: describedBy || undefined, invalid: Boolean(error) })}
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

export interface TextFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string | undefined;
  hint?: string | undefined;
  error?: string | undefined;
  mono?: boolean | undefined;
  disabled?: boolean | undefined;
  readOnly?: boolean | undefined;
  /** Text before and after the value inside the field: a unit, a currency. */
  suffix?: string | undefined;
  icon?: IconName | undefined;
  inputMode?: "text" | "numeric" | "decimal" | "search" | "url" | undefined;
  autoComplete?: "off" | "one-time-code" | "name" | "url" | undefined;
  maxLength?: number | undefined;
  /** Larger type, for a code the person types or reads out. */
  large?: boolean | undefined;
  /** A toolbar field (a search): one control as high as its neighbours, its label hidden but still its name.
   * Say what it takes in the placeholder. */
  compact?: boolean | undefined;
}

export function TextField(props: TextFieldProps) {
  const { label, value, onChange, placeholder, hint, error, mono, disabled, readOnly, suffix, icon, large } = props;
  const { platform } = useDevice();
  return (
    <Field label={label} hint={hint} error={error} compact={props.compact}>
      {({ id, describedBy, invalid }) => (
        <span
          className={css.input}
          data-invalid={invalid || undefined}
          data-disabled={disabled || undefined}
          data-large={large || undefined}
          data-touch={platform === "app" || undefined}
        >
          {icon ? <Icon name={icon} size={14} /> : null}
          <input
            id={id}
            className={css.inputControl}
            data-mono={mono || undefined}
            value={value}
            placeholder={placeholder}
            disabled={disabled}
            readOnly={readOnly}
            inputMode={props.inputMode}
            autoComplete={props.autoComplete ?? "off"}
            maxLength={props.maxLength}
            spellCheck={false}
            aria-invalid={invalid || undefined}
            aria-describedby={describedBy}
            onChange={(event) => onChange(event.target.value)}
          />
          {suffix ? <span className={css.suffix}>{suffix}</span> : null}
        </span>
      )}
    </Field>
  );
}

export interface SegmentedProps {
  label: string;
  value: string;
  options: { value: string; label: string; disabled?: boolean }[];
  /** A promise it returns, or the reads the change starts, keep the choice made busy until they are answered. */
  onChange: (value: string) => unknown;
  size?: "md" | "sm" | undefined;
}

/** A choice of a few, all visible: a radio group drawn as one bar. */
export function Segmented({ label, value, options, onChange, size = "md" }: SegmentedProps) {
  const { platform } = useDevice();
  const { busy, slow, detail, press } = useBusy({ key: `segmented:${label}`, supersede: true });
  const title = useSlowTitle(busy && slow);
  const waits = (option: string) => busy && (detail ?? value) === option;
  return (
    <div
      className={css.segmented}
      role="radiogroup"
      aria-label={label}
      title={title}
      aria-busy={busy || undefined}
      data-size={size}
      data-touch={platform === "app" || undefined}
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          aria-disabled={waits(option.value) || undefined}
          disabled={option.disabled}
          className={css.segment}
          onClick={() => {
            // The choice that waits takes no second press; another one goes through and takes its place.
            if (!waits(option.value)) {
              press(() => onChange(option.value), option.value);
            }
          }}
        >
          {waits(option.value) ? <Spinner size="sm" /> : null}
          {option.label}
        </button>
      ))}
    </div>
  );
}

export interface SwitchProps {
  label: string;
  checked: boolean;
  /** A promise it returns shows the switch working until it settles, and it takes no second press. */
  onChange: (checked: boolean) => unknown;
  hint?: string | undefined;
  disabled?: boolean | undefined;
}

export function Switch({ label, checked, onChange, hint, disabled }: SwitchProps) {
  const id = useId();
  const { platform } = useDevice();
  const { busy, slow, press } = useBusy({ kind: "write" });
  const title = useSlowTitle(busy && slow);
  return (
    <div className={css.toggle} data-switch data-touch={platform === "app" || undefined}>
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        aria-describedby={hint ? `${id}-hint` : undefined}
        aria-busy={busy || undefined}
        aria-disabled={busy || undefined}
        title={title}
        disabled={disabled}
        className={css.switch}
        onClick={() => {
          if (!busy) {
            press(() => onChange(!checked));
          }
        }}
      >
        <span className={css.track}>
          <span className={css.thumb}>{busy ? <Spinner size="sm" /> : null}</span>
        </span>
      </button>
      <span className={css.toggleText}>
        <span className={css.toggleLabel}>{label}</span>
        {hint ? (
          <span id={`${id}-hint`} className={css.hint}>
            {hint}
          </span>
        ) : null}
      </span>
    </div>
  );
}

export interface CheckboxProps {
  label: string;
  checked: boolean;
  /** A promise it returns shows a spinner beside the box until it settles, and the box takes no second press. */
  onChange: (checked: boolean) => unknown;
  hint?: string | undefined;
  disabled?: boolean | undefined;
  /** The label is hidden and stays the accessible name: a row selector in a table. */
  hideLabel?: boolean | undefined;
  /** The whole row or card the checkbox sits in is its target (a select mode): the checkbox takes the
   * size of a touch target on the app. Use with `hideLabel`; the row must be positioned. */
  fillRow?: boolean | undefined;
}

export function Checkbox({ label, checked, onChange, hint, disabled, hideLabel = false, fillRow = false }: CheckboxProps) {
  const id = useId();
  const { platform } = useDevice();
  const { busy, slow, press } = useBusy({ kind: "write" });
  const title = useSlowTitle(busy && slow);
  return (
    <div className={css.toggle} data-fill={fillRow || undefined} data-touch={(fillRow && platform === "app") || undefined}>
      <input
        id={id}
        type="checkbox"
        className={css.checkbox}
        checked={checked}
        disabled={disabled}
        aria-describedby={hint ? `${id}-hint` : undefined}
        aria-label={hideLabel ? label : undefined}
        aria-busy={busy || undefined}
        aria-disabled={busy || undefined}
        title={title}
        onChange={(event) => {
          if (!busy) {
            press(() => onChange(event.target.checked));
          }
        }}
      />
      {fillRow ? (
        <label className={css.fillLabel} htmlFor={id} aria-hidden="true">
          <span className={css.fillText}>{label}</span>
        </label>
      ) : null}
      {hideLabel ? null : (
        <label className={css.toggleText} htmlFor={id}>
          <span className={css.toggleLabel}>{label}</span>
          {hint ? (
            <span id={`${id}-hint`} className={css.hint}>
              {hint}
            </span>
          ) : null}
        </label>
      )}
      {busy ? (
        <span className={css.checkboxBusy}>
          <Spinner size="sm" />
        </span>
      ) : null}
    </div>
  );
}

export interface ProgressProps {
  label: string;
  /** 0 to 1; without it the bar is indeterminate. */
  value?: number | undefined;
  tone?: "accent" | "success" | "warning" | "danger" | undefined;
}

export function ProgressBar({ label, value, tone = "accent" }: ProgressProps) {
  const determinate = value !== undefined;
  return (
    <div
      className={css.progress}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={determinate ? Math.round(value * 100) : undefined}
    >
      <span
        className={css.progressBar}
        data-tone={tone}
        data-indeterminate={!determinate || undefined}
        style={determinate ? { width: `${Math.max(0, Math.min(1, value)) * 100}%` } : undefined}
      />
    </div>
  );
}
