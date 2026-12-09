import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./searchfield.module.css";

export interface SearchFieldProps {
  /** The field's name: read by screen readers, and shown as the placeholder. */
  label: string;
  value: string;
  onChange: (value: string) => void;
}

/** A search box that fits a toolbar line: no label above it. */
export function SearchField({ label, value, onChange }: SearchFieldProps) {
  const { platform, widthClass } = useDevice();
  const app = platform === "app";
  return (
    <div className={css.search} data-touch={app || undefined} data-phone={(app && widthClass === "phone") || undefined}>
      <Icon name="search" size={14} />
      <input
        type="search"
        className={css.input}
        aria-label={label}
        placeholder={label}
        autoComplete="off"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  );
}
