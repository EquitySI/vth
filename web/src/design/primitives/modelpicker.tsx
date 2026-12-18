import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useT } from "../../i18n";
import { useDevice } from "./device";
import { Icon } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import css from "./modelpicker.module.css";

// The model popover (UX-05), opened from the chip beside Send: a search, the models of the harness as rows (name, a
// line, a check on the chosen one) and a footer row "Effort" with the levels of the chosen model. Choosing a model
// keeps the popover open with the Effort row focused; a model without levels (antigravity) closes it. Up and Down
// move over the models, Tab or Right go to the Effort row, Left and Right pick between the levels, Enter chooses,
// Escape closes and returns to the chip. On the phone and the tablet it is a bottom sheet with Effort pinned at its end.

export interface ModelRow {
  id: string;
  name: string;
  note: string;
  /** Choosing it goes on to the Effort row. */
  hasLevels: boolean;
}

export interface LevelOption {
  value: string;
  label: string;
}

export interface ModelPickerProps {
  /** The chip's text, drawn before the chevron: "Sonnet 5.5" and the level. */
  modelText: string;
  levelText: string | null;
  /** The chip's brand icon is the harness menu's: this draws what stands before the text. */
  lead?: React.ReactNode;
  models: readonly ModelRow[];
  model: string;
  /** The levels of the chosen model; empty when it has none. */
  levels: readonly LevelOption[];
  level: string | null;
  onModel: (id: string) => void;
  onLevel: (value: string) => void;
  disabled?: boolean | undefined;
  /** What the popover shows at first (the gallery): open, the words in its search, the Effort row focused. */
  initial?: { open?: boolean; query?: string; zone?: "models" | "effort" } | undefined;
}

export function ModelPicker(props: ModelPickerProps) {
  const t = useT();
  const { models, model, levels, level, onModel, onLevel, disabled, initial } = props;
  const { platform } = useDevice();
  const id = useId();
  const [open, setOpen] = useState(initial?.open ?? false);
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const [query, setQuery] = useState(initial?.query ?? "");
  const [zone, setZone] = useState<"models" | "effort">(initial?.zone ?? "models");
  const search = useRef<HTMLInputElement>(null);
  const radios = useRef<(HTMLButtonElement | null)[]>([]);
  const words = query.trim().toLowerCase();
  const shown = words ? models.filter((row) => `${row.name} ${row.note} ${t(row.note)}`.toLowerCase().includes(words)) : models;
  const [active, setActive] = useState(Math.max(0, shown.findIndex((row) => row.id === model)));
  const close = useCallback(() => {
    setOpen(false);
    setQuery("");
    setZone("models");
  }, []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "top", "end", platform === "app");
  const back = () => {
    close();
    trigger?.focus();
  };
  const chosen = Math.max(0, levels.findIndex((entry) => entry.value === level));
  // A press that opens the popover moves the focus into it; one that is open from the start leaves it where it is.
  const pressed = useRef(false);
  useEffect(() => {
    if (!open || !pressed.current) {
      return;
    }
    if (zone === "effort") {
      radios.current[chosen]?.focus();
    } else {
      search.current?.focus();
    }
  }, [open, zone, chosen]);
  useEffect(() => {
    if (open && active >= 0) {
      document.getElementById(`${id}-model-${active}`)?.scrollIntoView?.({ block: "nearest" });
    }
  }, [open, active, id]);

  const pick = (row: ModelRow | undefined) => {
    if (!row) {
      return;
    }
    onModel(row.id);
    if (row.hasLevels) {
      setZone("effort");
    } else {
      back();
    }
  };
  const toEffort = () => {
    if (levels.length > 0) {
      setZone("effort");
    }
  };
  const onSearchKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (shown.length > 0) {
        setActive((at) => (at + (event.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length);
      }
    } else if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      pick(shown[active]);
    } else if (event.key === "ArrowRight" && event.currentTarget.selectionStart === query.length) {
      event.preventDefault();
      toEffort();
    } else if (event.key === "Tab" && !event.shiftKey && levels.length > 0) {
      event.preventDefault();
      toEffort();
    } else if (event.key === "Home" || event.key === "End") {
      // In the search box these move the caret.
    }
  };
  const onLevelKey = (event: KeyboardEvent<HTMLButtonElement>, at: number) => {
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const next = levels[(at + (event.key === "ArrowRight" ? 1 : -1) + levels.length) % levels.length];
      if (next) {
        onLevel(next.value);
        radios.current[levels.indexOf(next)]?.focus();
      }
    } else if (event.key === "ArrowUp" || (event.key === "Tab" && event.shiftKey)) {
      event.preventDefault();
      setZone("models");
      search.current?.focus();
    } else if (event.key === "Enter") {
      event.preventDefault();
      const picked = levels[at];
      if (picked) {
        onLevel(picked.value);
      }
      back();
    }
  };
  // Escape and a press outside close it and give the focus back to the chip: `usePopup` puts it on the layer stack (layers.ts).
  const activeId = open && shown[active] ? `${id}-model-${active}` : undefined;
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.chip}
        data-touch={platform === "app" || undefined}
        title="Model and reasoning level"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${id}-popup` : undefined}
        disabled={disabled}
        onClick={() => {
          pressed.current = !open;
          setActive(Math.max(0, models.findIndex((row) => row.id === model)));
          if (open) {
            close();
          } else {
            setOpen(true);
          }
        }}
      >
        {/* The name is the words on the chip (WCAG 2.5.3); the title says what it is. */}
        <span className={css.chipName}>{props.modelText}</span>
        {props.levelText ? (
          <>
            {" "}
            <span className={css.chipLevel}>{props.levelText}</span>
          </>
        ) : null}
        <Icon name="chevronUp" size={14} />
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div
            ref={popup}
            id={`${id}-popup`}
            className={`${menu.popup} ${css.popup}`}
            style={style}
            data-sheet={sheet || undefined}
            data-platform={platform}
            role="dialog"
            aria-label="Model and reasoning level"
          >
            {sheet ? <div className={menu.sheetTitle}>Model</div> : null}
            <div className={menu.search}>
              <Icon name="search" size={14} />
              <input
                ref={search}
                className={menu.searchInput}
                role="combobox"
                aria-expanded="true"
                aria-controls={`${id}-models`}
                aria-activedescendant={zone === "models" ? activeId : undefined}
                aria-label="Search models"
                placeholder="Search models"
                value={query}
                onChange={(event) => {
                  setQuery(event.target.value);
                  setActive(0);
                }}
                onFocus={() => setZone("models")}
                onKeyDown={onSearchKey}
              />
            </div>
            <div id={`${id}-models`} className={`${menu.list} ${css.models}`} role="listbox" aria-label="Models">
              {shown.length === 0 ? (
                <div className={menu.item} role="option" aria-selected="false" aria-disabled="true" tabIndex={-1}>
                  <span className={menu.itemText}>No match</span>
                </div>
              ) : null}
              {shown.map((row, at) => (
                <div
                  key={row.id}
                  id={`${id}-model-${at}`}
                  className={menu.item}
                  role="option"
                  aria-selected={row.id === model}
                  data-active={(zone === "models" && at === active) || undefined}
                  tabIndex={-1}
                  onPointerMove={() => setActive(at)}
                  onClick={() => pick(row)}
                  onKeyDown={(event) => (event.key === "Enter" ? pick(row) : undefined)}
                >
                  <span className={menu.itemText}>
                    <span className={menu.itemLabel}>{row.name}</span>
                    <span className={menu.itemDetail}>{row.note}</span>
                  </span>
                  {row.id === model ? <Icon name="check" size={14} /> : null}
                </div>
              ))}
            </div>
            {levels.length > 0 ? (
              <div className={css.effort} data-zone={zone === "effort" || undefined}>
                <span className={css.effortLabel} id={`${id}-effort`}>
                  Effort
                </span>
                <div className={css.levels} role="radiogroup" aria-labelledby={`${id}-effort`}>
                  {levels.map((entry, at) => (
                    <button
                      key={entry.value}
                      ref={(element) => {
                        radios.current[at] = element;
                      }}
                      type="button"
                      role="radio"
                      aria-checked={entry.value === level}
                      className={css.level}
                      data-touch={platform === "app" || undefined}
                      tabIndex={at === chosen ? 0 : -1}
                      onClick={() => {
                        onLevel(entry.value);
                        back();
                      }}
                      onKeyDown={(event) => onLevelKey(event, at)}
                    >
                      {entry.label}
                    </button>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        </Portal>
      ) : null}
    </>
  );
}
