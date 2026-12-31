import { useCallback, useEffect, useId, useState, type KeyboardEvent } from "react";
import { useDevice } from "./device";
import { HarnessIcon, harnessLabel } from "./harnessicon";
import { Icon } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import css from "./harnessselect.module.css";

// A select of harnesses (UX-05 A1), as the Create form and the agent's settings have it: the first row is the chat default,
// then every harness the PC lists, each with its mark and a state (Ready, or the reason it cannot be picked). It has the look and the keys of every select of the app.

export interface HarnessChoiceRow {
  id: string;
  /** What the PC calls it; left out, the word of its mark, or its name. */
  name?: string | undefined;
  ready: boolean;
  reason: string | null;
}

export interface HarnessSelectProps {
  label: string;
  /** null: the chat default. */
  value: string | null;
  rows: readonly HarnessChoiceRow[];
  onChange: (value: string | null) => void;
  /** The first row's name: "Chat default". Left out, no such row. */
  defaultLabel?: string | undefined;
  hint?: string | undefined;
  disabled?: boolean | undefined;
  defaultOpen?: boolean | undefined;
}

export function HarnessSelect({ label, value, rows, onChange, defaultLabel, hint, disabled, defaultOpen = false }: HarnessSelectProps) {
  const { platform } = useDevice();
  const id = useId();
  const [open, setOpen] = useState(defaultOpen);
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const entries: { id: string | null; name?: string | undefined; ready: boolean; reason: string | null }[] = [...(defaultLabel ? [{ id: null, ready: true, reason: null }] : []), ...rows];
  const usable = entries.flatMap((entry, at) => (entry.ready ? [at] : []));
  const at = Math.max(0, entries.findIndex((entry) => entry.id === value));
  const [active, setActive] = useState(at);
  const close = useCallback(() => setOpen(false), []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "start", platform === "app");
  useEffect(() => {
    if (open && !defaultOpen) {
      document.getElementById(`${id}-item-${active}`)?.focus();
    }
  }, [open, active, id, defaultOpen]);
  const pick = (index: number) => {
    const entry = entries[index];
    if (!entry?.ready) {
      return;
    }
    close();
    trigger?.focus();
    onChange(entry.id);
  };
  const move = (by: number) => {
    const place = usable.indexOf(active);
    const next = usable[(place + by + usable.length) % usable.length];
    if (next !== undefined) {
      setActive(next);
    }
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      move(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Tab") {
      close();
    }
  };
  const name = (harness: string | null): string => (harness === null ? (defaultLabel ?? "") : rows.find((row) => row.id === harness)?.name || harnessLabel(harness));
  return (
    <div className={menu.field} data-touch={platform === "app" || undefined}>
      <span className={menu.label} id={`${id}-label`}>
        {label}
      </span>
      <button
        ref={setTrigger}
        type="button"
        className={menu.control}
        aria-labelledby={`${id}-label ${id}-value`}
        aria-haspopup="listbox"
        aria-expanded={open}
        disabled={disabled}
        data-touch={platform === "app" || undefined}
        onClick={() => {
          setActive(at);
          setOpen((was) => !was);
        }}
      >
        {value ? <HarnessIcon harness={value} size={16} decorative /> : <Icon name="message" size={14} />}
        <span id={`${id}-value`} className={menu.value}>
          {name(value)}
        </span>
        <Icon name="chevronDown" size={14} />
      </button>
      {hint ? <span className={css.hint}>{hint}</span> : null}
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div className={`${menu.popup} ${css.popup}`} ref={popup} style={style} data-sheet={sheet || undefined} data-platform={platform} data-menu>
            <div className={menu.list} role="listbox" aria-label={label}>
              {entries.map((entry, index) => (
                <button
                  key={entry.id ?? "default"}
                  id={`${id}-item-${index}`}
                  type="button"
                  className={menu.item}
                  role="option"
                  aria-selected={entry.id === value}
                  aria-disabled={!entry.ready || undefined}
                  data-active={index === active || undefined}
                  tabIndex={index === active ? 0 : -1}
                  onClick={() => pick(index)}
                  onKeyDown={onKey}
                  onPointerMove={() => (entry.ready ? setActive(index) : undefined)}
                >
                  {entry.id ? <HarnessIcon harness={entry.id} size={16} decorative /> : <Icon name="message" size={14} />}
                  <span className={menu.itemText}>
                    <span className={menu.itemLabel}>{name(entry.id)}</span>
                    {entry.ready ? null : <span className={menu.itemDetail}>{entry.reason ?? "Not set up"}</span>}
                  </span>
                  {entry.ready && entry.id ? <span className={menu.itemHint}>Ready</span> : null}
                  {entry.id === value ? <Icon name="check" size={14} /> : null}
                </button>
              ))}
            </div>
          </div>
        </Portal>
      ) : null}
    </div>
  );
}
