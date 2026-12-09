import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./toolbarsearch.module.css";

export interface ToolbarSearchProps {
  /** The field's name; nothing draws it. */
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string | undefined;
}

/** A search box of one line for a toolbar: an icon, the text and a button that clears it. */
export function ToolbarSearch({ label, value, onChange, placeholder }: ToolbarSearchProps) {
  const { platform } = useDevice();
  return (
    <div className={css.box} data-touch={platform === "app" || undefined}>
      <Icon name="search" size={14} />
      <input
        type="search"
        className={css.input}
        aria-label={label}
        value={value}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
        onChange={(event) => onChange(event.target.value)}
      />
      {value === "" ? null : (
        <button type="button" className={css.clear} aria-label={`Clear ${label.toLowerCase()}`} onClick={() => onChange("")}>
          <Icon name="close" size={14} />
        </button>
      )}
    </div>
  );
}
