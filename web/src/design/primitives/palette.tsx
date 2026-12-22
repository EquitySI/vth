import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import { Button } from "./controls";
import { Icon, type IconName } from "./icons";
import { useLayer, useScrim } from "./layers";
import css from "./palette.module.css";
import { Kbd } from "./text";

export interface PaletteOption {
  id: string;
  label: string;
  /** A line after the label: what it is for, or where it is. */
  detail?: string | undefined;
  icon?: IconName | undefined;
  /** The kind of thing it is, in words: "Alpha", "Run". */
  kind?: string | undefined;
  /** The shortcut that does the same, one key per item: ["Ctrl", "J"]. */
  keys?: readonly string[] | undefined;
}

export interface PaletteGroup {
  id: string;
  label: string;
  options: readonly PaletteOption[];
  /** Said under the group when more than these match: "Showing 8 of 120. Keep typing to narrow." */
  more?: string | undefined;
}

export interface PaletteHint {
  keys: readonly string[];
  label: string;
}

export interface PaletteProps {
  /** The overlay's name for screen readers: "Command palette". */
  label: string;
  query: string;
  onQuery: (query: string) => void;
  placeholder?: string | undefined;
  groups: readonly PaletteGroup[];
  /** The id of the option the arrow keys are on; Enter runs it. */
  selected: string | null;
  onSelect: (id: string) => void;
  onRun: (id: string) => void;
  /** The arrow keys: 1 is down, -1 is up. The caller wraps at the ends. */
  onMove: (delta: 1 | -1) => void;
  onRunSelected: () => void;
  /** Escape and the Close button. */
  onClose: () => void;
  /** What it says when nothing matches. */
  empty: ReactNode;
  /** A line between the box and the list: what is missing and why. */
  note?: ReactNode | undefined;
  /** The keys it understands, shown at the foot. */
  hints: readonly PaletteHint[];
}

const TABBABLE = 'input:not([disabled]), button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])';

/** A search box over a short list, over everything else: the keyboard moves through the options while the focus
 * stays in the box (the combobox pattern: the box names the option it is on). It takes the focus when it opens,
 * gives it back when it closes, keeps Tab inside, and closes on Escape. */
export function Palette({
  label,
  query,
  onQuery,
  placeholder,
  groups,
  selected,
  onSelect,
  onRun,
  onMove,
  onRunSelected,
  onClose,
  empty,
  note,
  hints,
}: PaletteProps) {
  const base = useId();
  const listId = `${base}-list`;
  const optionId = (id: string) => `${base}-option-${id}`;
  const input = useRef<HTMLInputElement>(null);
  const dialog = useRef<HTMLDivElement>(null);
  const current = useRef<HTMLDivElement>(null);
  const count = groups.reduce((total, group) => total + group.options.length, 0);

  useEffect(() => {
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    return () => before?.focus();
  }, []);

  useEffect(() => {
    input.current?.focus();
  }, []);

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Tab" || !dialog.current) {
        return;
      }
      // The overlay is modal: Tab goes round the box and its buttons and never reaches the page behind it.
      const stops = Array.from(dialog.current.querySelectorAll<HTMLElement>(TABBABLE));
      const first = stops[0];
      const last = stops[stops.length - 1];
      const on = document.activeElement;
      if (!first || !last) {
        event.preventDefault();
        dialog.current.focus();
      } else if (!dialog.current.contains(on) || (event.shiftKey && (on === first || on === dialog.current))) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      } else if (!event.shiftKey && on === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  useLayer(true, { onEscape: onClose });
  const scrim = useScrim(onClose, () => true);

  useEffect(() => {
    current.current?.scrollIntoView?.({ block: "nearest" });
  }, [selected]);

  const onInputKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      onMove(1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      onMove(-1);
    } else if (event.key === "Enter") {
      event.preventDefault();
      onRunSelected();
    }
  };

  return (
    <div className={css.scrim} {...scrim}>
      <div ref={dialog} className={css.palette} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1}>
        <div className={css.search}>
          <Icon name="search" size={20} />
          <input
            ref={input}
            className={css.input}
            type="text"
            role="combobox"
            aria-label="Search commands, screens and objects"
            aria-autocomplete="list"
            aria-expanded={count > 0}
            aria-controls={listId}
            aria-activedescendant={selected !== null && count > 0 ? optionId(selected) : undefined}
            autoComplete="off"
            spellCheck={false}
            placeholder={placeholder}
            value={query}
            onChange={(event) => onQuery(event.target.value)}
            onKeyDown={onInputKey}
          />
          <Button label="Close" iconOnly icon="close" variant="ghost" onPress={onClose} />
        </div>
        {note ? <div className={css.note}>{note}</div> : null}
        {count === 0 ? (
          <div className={css.empty} role="status">
            {empty}
          </div>
        ) : (
          <div id={listId} className={css.list} role="listbox" aria-label="Results">
            {groups
              .filter((group) => group.options.length > 0)
              .map((group) => (
                <div key={group.id} className={css.group} role="group" aria-labelledby={`${base}-group-${group.id}`}>
                  <div id={`${base}-group-${group.id}`} className={css.groupLabel}>
                    {group.label}
                  </div>
                  {group.options.map((option) => {
                    const on = option.id === selected;
                    return (
                      <div
                        key={option.id}
                        ref={on ? current : undefined}
                        id={optionId(option.id)}
                        className={css.option}
                        role="option"
                        tabIndex={-1}
                        aria-selected={on}
                        data-selected={on || undefined}
                        onClick={() => onRun(option.id)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") {
                            onRun(option.id);
                          }
                        }}
                        onMouseMove={() => (on ? undefined : onSelect(option.id))}
                      >
                        {option.icon ? (
                          <span className={css.icon}>
                            <Icon name={option.icon} size={18} />
                          </span>
                        ) : null}
                        <span className={css.text}>
                          <span className={css.label} dir="auto">
                            {option.label}
                          </span>
                          {option.detail ? (
                            <span className={css.detail} dir="auto">
                              {option.detail}
                            </span>
                          ) : null}
                        </span>
                        {option.kind ? <span className={css.kind}>{option.kind}</span> : null}
                        {option.keys ? <Kbd keys={[...option.keys]} /> : null}
                      </div>
                    );
                  })}
                  {group.more ? <div className={css.more}>{group.more}</div> : null}
                </div>
              ))}
          </div>
        )}
        <div className={css.hints}>
          {hints.map((hint) => (
            <span key={hint.label} className={css.hint}>
              <Kbd keys={[...hint.keys]} />
              {hint.label}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
