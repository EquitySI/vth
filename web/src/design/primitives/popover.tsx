import { useCallback, useEffect, useEffectEvent, useId, useRef, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import { useDevice } from "./device";
import { Icon, type IconName } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import css from "./popover.module.css";

// A popup that holds a short list with its own actions, opened from a button of the top bar. It has the
// look of the menus (menu.module.css); on a phone it is a sheet from the bottom edge.

const scrollable = { tabIndex: 0 } as const;

export interface PopoverProps {
  /** The button's accessible name; it starts with the words it shows. */
  label: string;
  icon: IconName;
  /** The words beside the icon; a narrow bar keeps the icon and the value. */
  text: string;
  value?: string | undefined;
  tone?: "danger" | undefined;
  /** The popup's heading and name. */
  title: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
}

const TABBABLE = 'input:not([disabled]), button:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])';

export function Popover(props: PopoverProps) {
  const { open, onOpenChange } = props;
  const { platform } = useDevice();
  const id = useId();
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  // A press moves the focus into the popup; one that is open from the start leaves it where it is.
  const pressed = useRef(false);
  const close = useCallback(() => onOpenChange(false), [onOpenChange]);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "end");
  useEffect(() => {
    if (open && pressed.current) {
      popup.current?.focus();
    }
    pressed.current = false;
  }, [open, popup]);
  // Escape and a press outside are the layer's (menu.tsx usePopup); this is Tab. The latest `close` and `trigger`, so the
  // listener below stays put while the host renders.
  const onKey = useEffectEvent((event: KeyboardEvent) => {
    // The popup sits at the end of the page, so Tab past its last control (or Shift+Tab before its first) would leave
    // the page. It closes instead and the focus goes back to the trigger, from where the Tab carries on.
    const box = popup.current;
    if (event.key !== "Tab" || !box?.contains(document.activeElement)) {
      return;
    }
    const stops = Array.from(box.querySelectorAll<HTMLElement>(TABBABLE));
    const on = document.activeElement;
    const edge = event.shiftKey ? stops[0] : stops[stops.length - 1];
    if (stops.length === 0 || on === edge || (event.shiftKey && on === box)) {
      if (event.shiftKey) {
        event.preventDefault();
      }
      trigger?.focus();
      close();
    }
  });
  useEffect(() => {
    if (!open) {
      return undefined;
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.trigger}
        data-tone={props.tone}
        aria-label={props.label}
        title={props.label}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${id}-popup` : undefined}
        onClick={() => {
          pressed.current = !open;
          onOpenChange(!open);
        }}
      >
        <Icon name={props.icon} size={14} />
        <span className={css.text}>{props.text}</span>
        {/* The space keeps the words and the count two words in the button's text. */}
        {props.value ? " " : null}
        {props.value ? <span className={css.value}>{props.value}</span> : null}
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
            aria-label={props.title}
            tabIndex={-1}
          >
            <div className={css.head}>
              <h2 className={css.title}>{props.title}</h2>
              <button type="button" className={css.close} aria-label={`Close ${props.title}`} onClick={() => {
                close();
                trigger?.focus();
              }}>
                <Icon name="close" size={14} />
              </button>
            </div>
            <div className={css.body}>{props.children}</div>
          </div>
        </Portal>
      ) : null}
    </>
  );
}

export interface PopoverRowProps {
  title: string;
  /** A word for the state, with its tone. */
  state: { word: string; tone: "info" | "success" | "danger" | "muted" };
  /** A second line: how far, since when, or why it failed. */
  detail: string;
  /** 0 to 1 while it runs. */
  progress?: number | undefined;
  fresh?: boolean | undefined;
  action?: { label: string; context: string; onPress: () => void } | undefined;
}

export function PopoverList({ label, children }: { label: string; children: ReactNode }) {
  return (
    // A list that scrolls takes the keyboard focus, so it can be read to its end without a pointer.
    <div className={css.list} role="region" aria-label={label} {...scrollable}>
      <ul className={css.rows}>{children}</ul>
    </div>
  );
}

export function PopoverRow(props: PopoverRowProps) {
  const t = useT();
  return (
    <li className={css.row} data-fresh={props.fresh || undefined}>
      <div className={css.rowText}>
        <span className={css.rowTitle} dir="auto">
          {props.title}
        </span>
        <span className={css.rowDetail}>
          <span className={css.state} data-tone={props.state.tone}>
            {props.fresh ? `${t("New")} · ${t(props.state.word)}` : props.state.word}
          </span>
          {" · "}
          {props.detail}
        </span>
        {props.progress === undefined ? null : (
          <progress className={css.progress} value={props.progress} max={1} aria-label={`${props.title} progress`} />
        )}
      </div>
      {props.action ? (
        <button type="button" className={css.action} aria-label={`${props.action.label} ${props.action.context}`} onClick={props.action.onPress}>
          {props.action.label}
        </button>
      ) : null}
    </li>
  );
}

export function PopoverNote({ children }: { children: ReactNode }) {
  return <div className={css.noteBody}>{children}</div>;
}
