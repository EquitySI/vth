import { useCallback, useEffect, useId, useState, type KeyboardEvent } from "react";
import { PROVIDER_STATE_WORD, sameHarness, type ProviderInfo } from "../contract/providers";
import { useDevice } from "./device";
import { HarnessBadge } from "./harnessbadge";
import { Icon } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import css from "./providerselect.module.css";

// The harness (provider) choice of an agent (UX-07 E1): the one dropdown of the app with the harnesses the PC lists, each with its
// badge and a state word (Ready, Not installed, Needs login). One that is not ready is shown with what to do about it and
// cannot be picked. The first row is the chat default when `defaultLabel` says so.

export interface ProviderSelectProps {
  label: string;
  /** The harness as the agent stores it (`claude`, `demo-harness`); null: the chat default. One that is no row is
   * shown under its own name. */
  value: string | null;
  providers: readonly ProviderInfo[];
  /** The harness picked, by the name the PC has for it. */
  onChange: (value: ProviderInfo["id"] | null) => void;
  defaultLabel?: string | undefined;
  hint?: string | undefined;
  disabled?: boolean | undefined;
  defaultOpen?: boolean | undefined;
}

interface Entry {
  id: ProviderInfo["id"] | null;
  name: string;
  state: ProviderInfo["state"];
  hint: string | null;
}

export function ProviderSelect({ label, value, providers, onChange, defaultLabel, hint, disabled, defaultOpen = false }: ProviderSelectProps) {
  const { platform } = useDevice();
  const id = useId();
  const [open, setOpen] = useState(defaultOpen);
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const entries: Entry[] = [
    ...(defaultLabel ? [{ id: null, name: defaultLabel, state: "ready" as const, hint: null }] : []),
    ...providers.map((entry) => ({ id: entry.id, name: entry.name, state: entry.state, hint: entry.hint })),
  ];
  const usable = entries.flatMap((entry, at) => (entry.state === "ready" ? [at] : []));
  const at = Math.max(0, entries.findIndex((entry) => sameHarness(entry.id, value)));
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
    if (entry?.state !== "ready") {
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
  const shown = entries.find((entry) => sameHarness(entry.id, value));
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
        {value ? <HarnessBadge harness={value} size={20} /> : <Icon name="message" size={14} />}
        <span id={`${id}-value`} className={menu.value}>
          {shown?.name ?? value ?? ""}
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
                  aria-selected={sameHarness(entry.id, value)}
                  aria-disabled={entry.state !== "ready" || undefined}
                  data-active={index === active || undefined}
                  tabIndex={index === active ? 0 : -1}
                  onClick={() => pick(index)}
                  onKeyDown={onKey}
                  onPointerMove={() => (entry.state === "ready" ? setActive(index) : undefined)}
                >
                  {entry.id ? <HarnessBadge harness={entry.id} size={20} /> : <Icon name="message" size={14} />}
                  <span className={menu.itemText}>
                    <span className={menu.itemLabel}>{entry.name}</span>
                    {entry.hint ? <span className={menu.itemDetail}>{entry.hint}</span> : null}
                  </span>
                  {entry.id ? (
                    <span className={css.state}>
                      <Icon name={entry.state === "ready" ? "zap" : entry.state === "needs-login" ? "lock" : "alert"} size={14} />
                      {PROVIDER_STATE_WORD[entry.state]}
                    </span>
                  ) : null}
                  {sameHarness(entry.id, value) ? <Icon name="check" size={14} /> : null}
                </button>
              ))}
            </div>
          </div>
        </Portal>
      ) : null}
    </div>
  );
}
