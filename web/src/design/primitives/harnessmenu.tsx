import { useCallback, useEffect, useId, useState, type KeyboardEvent } from "react";
import { useDevice } from "./device";
import { HarnessBadge } from "./harnessbadge";
import { HarnessIcon, harnessLabel, isDrawnHarness } from "./harnessicon";
import { Icon } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import css from "./harnessmenu.module.css";

// The harness menu (UX-05): opened from the brand icon beside the model chip and from the New session menu. Four rows,
// each the brand icon, the name and a state (Ready, or the reason it cannot be picked: "Sign in on the PC"), and a
// check on the current one. A harness beyond the four that have a mark is drawn with its badge. It has the look and the keys of every menu of the app (menu.module.css).

function Mark({ harness }: { harness: string }) {
  return isDrawnHarness(harness) ? <HarnessIcon harness={harness} size={16} decorative /> : <HarnessBadge harness={harness} size={16} />;
}

export interface HarnessRow {
  /** The name `chat harnesses list` has. */
  id: string;
  name: string;
  ready: boolean;
  /** Why it cannot be picked; null when it is ready. */
  reason: string | null;
}

export interface HarnessMenuProps {
  current: string;
  rows: readonly HarnessRow[];
  onPick: (id: string) => void;
  /** The popup's heading and name: "Switch harness for this chat". */
  title: string;
  disabled?: boolean | undefined;
  /** Open from the start (the gallery draws the open menu). */
  defaultOpen?: boolean | undefined;
}

export function HarnessMenu({ current, rows, onPick, title, disabled, defaultOpen = false }: HarnessMenuProps) {
  const { platform } = useDevice();
  const id = useId();
  const [open, setOpen] = useState(defaultOpen);
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const usable = rows.flatMap((row, at) => (row.ready ? [at] : []));
  const [active, setActive] = useState(Math.max(0, rows.findIndex((row) => row.id === current)));
  const close = useCallback(() => setOpen(false), []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "top", "start", platform === "app");
  const back = () => {
    close();
    trigger?.focus();
  };
  useEffect(() => {
    if (open && !defaultOpen) {
      document.getElementById(`${id}-item-${active}`)?.focus();
    }
  }, [open, active, id, defaultOpen]);
  // Escape and a press outside close it and give the focus back to the mark: `usePopup` puts it on the layer stack (layers.ts).
  const pick = (row: HarnessRow) => {
    if (!row.ready) {
      return;
    }
    back();
    if (row.id !== current) {
      onPick(row.id);
    }
  };
  const move = (by: number) => {
    const at = usable.indexOf(active);
    const next = usable[(at === -1 ? (by > 0 ? 0 : usable.length - 1) : at + by + usable.length) % usable.length];
    if (next !== undefined) {
      setActive(next);
    }
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      move(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      setActive((event.key === "Home" ? usable[0] : usable[usable.length - 1]) ?? active);
    } else if (event.key === "Tab") {
      close();
    }
  };
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.trigger}
        data-touch={platform === "app" || undefined}
        aria-label={`Harness: ${harnessLabel(current)}. ${title}`}
        title={title}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? `${id}-menu` : undefined}
        disabled={disabled}
        onClick={() => {
          setActive(Math.max(0, rows.findIndex((row) => row.id === current)));
          setOpen((was) => !was);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowUp" || event.key === "ArrowDown") {
            event.preventDefault();
            setOpen(true);
          }
        }}
      >
        <Mark harness={current} />
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div className={`${menu.popup} ${css.popup}`} ref={popup} style={style} data-sheet={sheet || undefined} data-platform={platform} data-menu>
            {sheet ? <div className={menu.sheetTitle}>{title}</div> : <div className={menu.header}>{title}</div>}
            <div id={`${id}-menu`} className={menu.list} role="menu" aria-label={title}>
              {rows.map((row, at) => (
                <button
                  key={row.id}
                  id={`${id}-item-${at}`}
                  type="button"
                  className={menu.item}
                  role="menuitemradio"
                  aria-checked={row.id === current}
                  aria-disabled={!row.ready || undefined}
                  data-active={at === active || undefined}
                  tabIndex={at === active ? 0 : -1}
                  onClick={() => pick(row)}
                  onKeyDown={onKey}
                  onPointerMove={() => (row.ready ? setActive(at) : undefined)}
                >
                  <Mark harness={row.id} />
                  <span className={menu.itemText}>
                    <span className={menu.itemLabel}>{row.name}</span>
                    {row.ready ? null : <span className={menu.itemDetail}>{row.reason ?? "Not set up"}</span>}
                  </span>
                  {row.ready ? <span className={menu.itemHint}>Ready</span> : null}
                  {row.id === current ? <Icon name="check" size={14} /> : null}
                </button>
              ))}
            </div>
          </div>
        </Portal>
      ) : null}
    </>
  );
}
