import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useT } from "../../i18n";
import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./multiselect.module.css";
import menu from "./menu.module.css";
import { Portal, usePopup, type Option } from "./menu";

// A pick of many from a long list, in the one dropdown style of menu.tsx. The popup STAYS OPEN while you pick: each press
// toggles one option. The picked ones are chips beside the trigger (three, then "+n"), each with a remove button.
// Only a window of the list is drawn (50 rows), so a list of 40,000 symbols is searched, never drawn whole.

export interface MultiSelectProps {
  /** The control's name: "Symbols". */
  label: string;
  /** What one option is, for the count on the trigger: "3 symbols". */
  unit: { one: string; other: string };
  options: readonly Option[];
  /** The picked values, in the order they were picked. */
  values: readonly string[];
  onChange: (values: string[]) => void;
  /** What the trigger says while nothing is picked: "All symbols". */
  placeholder?: string | undefined;
  /** The list holds more than `options` (a window of a longer one): how many in all, for the line under the search. */
  total?: number | undefined;
  disabled?: boolean | undefined;
  /** Open at first: the gallery draws the open popup with it. */
  defaultOpen?: boolean | undefined;
  /** No chips beside the trigger (the caller draws them). */
  noChips?: boolean | undefined;
}

/** How many rows of the list are drawn at once. */
export const WINDOW = 50;
/** How many chips stay beside the trigger. */
export const CHIPS = 3;

export function MultiSelect(props: MultiSelectProps) {
  const t = useT();
  const { label, unit, options, values, onChange, placeholder, total, disabled } = props;
  const { platform } = useDevice();
  const id = useId();
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const search = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(Boolean(props.defaultOpen));
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const words = query.trim().toLowerCase();
  const found = words ? options.filter((option) => `${option.label} ${option.detail ?? ""}`.toLowerCase().includes(words)) : options;
  const shown = found.slice(0, WINDOW);
  const all = total ?? options.length;
  const close = useCallback(() => {
    setOpen(false);
    setQuery("");
  }, []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "start");

  useEffect(() => {
    if (open) {
      search.current?.focus();
    }
  }, [open]);
  useEffect(() => {
    if (open) {
      document.getElementById(`${id}-option-${active}`)?.scrollIntoView?.({ block: "nearest" });
    }
  }, [open, active, id]);

  const toggle = (value: string) => {
    onChange(values.includes(value) ? values.filter((item) => item !== value) : [...values, value]);
  };
  const selectShown = () => {
    const next = [...values];
    for (const option of shown) {
      if (!option.disabled && !next.includes(option.value)) {
        next.push(option.value);
      }
    }
    onChange(next);
  };
  const clear = () => onChange([]);
  const back = () => {
    close();
    trigger?.focus();
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (shown.length > 0) {
        setActive((at) => (at + (event.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length);
      }
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      setActive(event.key === "Home" ? 0 : Math.max(0, shown.length - 1));
    } else if (event.key === "Enter" || event.key === " ") {
      // The popup stays open: Space and Enter toggle the option the arrows are on. Symbols hold no space, so Space is not a letter here.
      event.preventDefault();
      const option = shown[active];
      if (option && !option.disabled) {
        toggle(option.value);
      }
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      back();
    } else if (event.key === "Tab") {
      trigger?.focus();
      close();
    }
  };

  const noun = (count: number) => t(count === 1 ? unit.one : unit.other);
  const text = values.length === 0 ? (placeholder ?? `All ${unit.other}`) : `${values.length} ${noun(values.length)}`;
  const chips = values.slice(0, CHIPS);
  const rest = values.length - chips.length;
  const labelOf = (value: string) => options.find((option) => option.value === value)?.label ?? value;
  const activeId = open && shown[active] ? `${id}-option-${active}` : undefined;

  return (
    <div className={css.root}>
      <div className={menu.field}>
        <span id={`${id}-label`} className={menu.label}>
          {label}
        </span>
        <button
          ref={setTrigger}
          type="button"
          className={menu.control}
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-controls={open ? `${id}-list` : undefined}
          aria-label={`${text}, ${t(label)}`}
          data-touch={platform === "app" || undefined}
          data-picked={values.length > 0 || undefined}
          disabled={disabled}
          onClick={() => (open ? back() : (setActive(0), setOpen(true)))}
          onKeyDown={(event) => {
            if (!open && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
              event.preventDefault();
              setActive(0);
              setOpen(true);
            }
          }}
        >
          <span className={menu.value}>{text}</span>
          <Icon name="chevronDown" size={14} />
        </button>
      </div>
      {props.noChips || values.length === 0 ? null : (
        <ul className={css.chips} aria-label={t("Picked {}", t(label).toLowerCase())}>
          {chips.map((value) => (
            <li key={value} className={css.chip}>
              <span className={css.chipText} translate="no">
                {labelOf(value)}
              </span>
              <button type="button" className={css.remove} aria-label={`${t("Remove")} ${labelOf(value)}`} disabled={disabled} onClick={() => toggle(value)}>
                <Icon name="close" size={14} />
              </button>
            </li>
          ))}
          {rest > 0 ? (
            <li className={css.more} title={values.slice(CHIPS).map(labelOf).join(", ")}>
              {`+${rest}`}
            </li>
          ) : null}
        </ul>
      )}
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div ref={popup} className={menu.popup} style={style} data-sheet={sheet || undefined} data-platform={platform} data-multi>
            {sheet ? <div className={menu.sheetTitle}>{label}</div> : null}
            <div className={menu.search}>
              <Icon name="search" size={14} />
              <input
                ref={search}
                className={menu.searchInput}
                role="combobox"
                aria-expanded="true"
                aria-controls={`${id}-list`}
                aria-activedescendant={activeId}
                aria-label={`${t("Search")} ${t(label).toLowerCase()}`}
                placeholder={t("Search")}
                autoComplete="off"
                value={query}
                onChange={(event) => {
                  setQuery(event.target.value);
                  setActive(0);
                }}
                onKeyDown={onKey}
              />
            </div>
            <div className={css.tools}>
              <span className={css.count} role="status">
                {found.length > WINDOW
                  ? t("Showing {} of {}. Search to narrow.", String(WINDOW), found.length.toLocaleString("en-US"))
                  : words
                    ? t("{} found", found.length.toLocaleString("en-US"))
                    : t("{} of {} picked", String(values.length), all.toLocaleString("en-US"))}
              </span>
              <button type="button" className={css.tool} disabled={shown.length === 0} onClick={selectShown} onKeyDown={onKey}>
                {found.length > WINDOW ? t("Select these {}", String(WINDOW)) : t("Select all")}
              </button>
              <button type="button" className={css.tool} disabled={values.length === 0} onClick={clear} onKeyDown={onKey}>
                {t("Clear")}
              </button>
            </div>
            <div id={`${id}-list`} className={menu.list} role="listbox" aria-multiselectable="true" aria-labelledby={`${id}-label`}>
              {shown.length === 0 ? (
                <div className={menu.item} role="option" aria-selected="false" aria-disabled="true" tabIndex={-1}>
                  <span className={menu.itemText}>{t("No match")}</span>
                </div>
              ) : null}
              {shown.map((option, index) => {
                const picked = values.includes(option.value);
                return (
                  <div
                    key={option.value}
                    id={`${id}-option-${index}`}
                    className={menu.item}
                    role="option"
                    aria-selected={picked}
                    aria-disabled={option.disabled || undefined}
                    data-value={option.value}
                    data-active={index === active || undefined}
                    tabIndex={-1}
                    onClick={() => (option.disabled ? undefined : toggle(option.value))}
                    onKeyDown={onKey}
                    onPointerMove={() => (option.disabled ? undefined : setActive(index))}
                  >
                    <span className={css.box} data-on={picked || undefined} aria-hidden="true">
                      {picked ? <Icon name="check" size={14} /> : null}
                    </span>
                    <span className={menu.itemText}>
                      <span className={menu.itemLabel}>{option.label}</span>
                      {option.detail ? <span className={menu.itemDetail}>{option.detail}</span> : null}
                    </span>
                    {option.hint ? <span className={menu.itemHint}>{option.hint}</span> : null}
                  </div>
                );
              })}
            </div>
          </div>
        </Portal>
      ) : null}
    </div>
  );
}
