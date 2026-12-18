import { Icon } from "./icons";
import css from "./symbolchips.module.css";

// The symbols a plugin charts: one chip each (choose it, or take it off), and a small field to add another.

export interface SymbolChipsProps {
  /** The group's name: "Symbols". */
  label: string;
  chips: readonly string[];
  selected: string;
  onSelect: (symbol: string) => void;
  onRemove: (symbol: string) => void;
  add: {
    /** The field's name and placeholder: "Add a symbol". */
    label: string;
    /** The button's name: "Add". */
    button: string;
    value: string;
    onChange: (value: string) => void;
    onSubmit: () => void;
    /** Why the last try was refused. */
    error: string | null;
  };
}

/** Symbol chips with a remove x on each and an add field. */
export function SymbolChips({ label, chips, selected, onSelect, onRemove, add }: SymbolChipsProps) {
  return (
    <div className={css.symbols}>
      <div className={css.scroller} role="group" aria-label={label}>
        <ul className={css.list}>
          {chips.map((symbol) => (
            <li key={symbol} className={css.chip} data-selected={symbol === selected || undefined}>
              <button type="button" className={css.pick} aria-pressed={symbol === selected} onClick={() => onSelect(symbol)}>
                {symbol === selected ? <Icon name="check" size={14} /> : null}
                <span className={css.text} translate="no">
                  {symbol}
                </span>
              </button>
              <button type="button" className={css.remove} aria-label={`Remove ${symbol}`} onClick={() => onRemove(symbol)}>
                <Icon name="close" size={14} />
              </button>
            </li>
          ))}
        </ul>
      </div>
      <form
        className={css.add}
        onSubmit={(event) => {
          event.preventDefault();
          add.onSubmit();
        }}
      >
        <div className={css.field} data-invalid={add.error ? true : undefined}>
          <input
            type="text"
            className={css.input}
            aria-label={add.label}
            placeholder={add.label}
            aria-invalid={add.error ? true : undefined}
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            value={add.value}
            onChange={(event) => add.onChange(event.target.value)}
          />
          <button type="submit" className={css.addButton} aria-label={add.button}>
            <Icon name="plus" size={14} />
          </button>
        </div>
        {add.error ? (
          <span className={css.error} role="alert">
            <Icon name="alert" size={14} />
            <span>{add.error}</span>
          </span>
        ) : null}
      </form>
    </div>
  );
}
