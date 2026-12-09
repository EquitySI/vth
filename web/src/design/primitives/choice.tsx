import { useId } from "react";
import css from "./choice.module.css";
import { Icon } from "./icons";

export interface ChoiceOption {
  value: string;
  label: string;
  /** A line under the label; a disabled option says here why it is off and what to do. */
  detail?: string | undefined;
  disabled?: boolean | undefined;
}

export interface ChoiceGroup {
  label: string;
  /** What the group means, under its label. */
  hint?: string | undefined;
  options: ChoiceOption[];
}

export interface ChoiceGroupsProps {
  /** The question all groups answer; read out with the first group. */
  label: string;
  groups: ChoiceGroup[];
  value: string;
  onChange: (value: string) => void;
  error?: string | undefined;
}

/** One choice out of several named groups, all visible: radio buttons under group headings. An option can be
 * off and say why. Arrow keys move through all groups as one list. */
export function ChoiceGroups({ label, groups, value, onChange, error }: ChoiceGroupsProps) {
  const id = useId();
  return (
    <fieldset className={css.fieldset} aria-describedby={error ? `${id}-error` : undefined}>
      <legend className={css.legend}>{label}</legend>
      <div className={css.wrap}>
        <div className={css.groups}>
          {groups.map((group, groupIndex) => (
            <div key={group.label} className={css.group} role="group" aria-labelledby={`${id}-g${groupIndex}`}>
              <span id={`${id}-g${groupIndex}`} className={css.groupLabel}>
                {group.label}
              </span>
              {group.hint ? <span className={css.groupHint}>{group.hint}</span> : null}
              {group.options.map((option) => (
                <label
                  key={option.value}
                  className={css.option}
                  data-disabled={option.disabled || undefined}
                  data-checked={option.value === value || undefined}
                >
                  <input
                    type="radio"
                    className={css.radio}
                    name={id}
                    value={option.value}
                    checked={option.value === value}
                    disabled={option.disabled}
                    aria-describedby={option.detail ? `${id}-${option.value}-detail` : undefined}
                    onChange={() => onChange(option.value)}
                  />
                  <span className={css.optionText}>
                    <span className={css.optionLabel}>{option.label}</span>
                    {option.detail ? (
                      <span id={`${id}-${option.value}-detail`} className={css.optionDetail}>
                        {option.detail}
                      </span>
                    ) : null}
                  </span>
                </label>
              ))}
            </div>
          ))}
        </div>
      </div>
      {error ? (
        <span id={`${id}-error`} className={css.error}>
          <Icon name="alert" size={14} />
          <span>{error}</span>
        </span>
      ) : null}
    </fieldset>
  );
}
