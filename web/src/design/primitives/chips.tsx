import css from "./chips.module.css";
import { Button } from "./controls";
import { useDevice } from "./device";
import { Icon } from "./icons";

export interface Chip {
  id: string;
  /** What the filter holds, in words: "close is above 40,000". */
  label: string;
}

export interface FilterChipsProps {
  /** The group's name. */
  label: string;
  chips: readonly Chip[];
  onRemove: (id: string) => void;
  onClear: () => void;
  /** The button that takes every filter off; "Clear" when left out. */
  clearLabel?: string | undefined;
}

/** The filters that are on: each one a chip that takes itself off, and one button that takes all off. */
export function FilterChips({ label, chips, onRemove, onClear, clearLabel = "Clear" }: FilterChipsProps) {
  const { platform } = useDevice();
  return (
    <div className={css.chips} role="group" aria-label={label}>
      <ul className={css.list}>
        {chips.map((chip) => (
          <li key={chip.id} className={css.item}>
            <button
              type="button"
              className={css.chip}
              data-touch={platform === "app" || undefined}
              aria-label={`${chip.label}, remove filter`}
              onClick={() => onRemove(chip.id)}
            >
              <span className={css.text}>{chip.label}</span>
              <Icon name="close" size={14} />
            </button>
          </li>
        ))}
      </ul>
      <Button variant="link" label={clearLabel} onPress={onClear} />
    </div>
  );
}
