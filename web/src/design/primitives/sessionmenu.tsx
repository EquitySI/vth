import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useT } from "../../i18n";
import type { HarnessId } from "../contract/chatStream";
import { useDevice } from "./device";
import { HarnessIcon } from "./harnessicon";
import { Icon } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import css from "./sessionmenu.module.css";

// The New session menu (UX-05 A1), on the agent's page and as the choices of a row's New session. On top a search field
// for the agent's sessions. Then "Renew Home session - starts fresh" (a Home session is never deleted or renamed, only
// renewed), then "New session with:" and the four harnesses, each the brand icon, the name and a state: Ready, or the
// reason it cannot be picked ("Sign in on the PC"), disabled.

export interface SessionHarness {
  id: HarnessId;
  name: string;
  ready: boolean;
  reason: string | null;
}

export interface SessionHit {
  id: string;
  title: string;
  /** "5 min ago". */
  when: string;
  home: boolean;
}

export interface SessionChoicesProps {
  harnesses: readonly SessionHarness[];
  sessions?: readonly SessionHit[] | undefined;
  /** Renew is not offered (a list row of an agent without a Home). */
  noRenew?: boolean | undefined;
  onRenew: () => void;
  onNew: (harness: HarnessId) => void;
  onOpen?: ((id: string) => void) | undefined;
  /** The search text and what it found are held by the caller (the gallery draws a search). */
  query?: string | undefined;
  onQuery?: ((value: string) => void) | undefined;
  /** The first row takes the focus when this mounts. */
  focusFirst?: boolean | undefined;
  /** Escape or a pick: the caller closes. */
  onDone?: (() => void) | undefined;
}

type Choice = { kind: "renew" } | { kind: "harness"; id: HarnessId } | { kind: "session"; id: string };

/** The list of choices, for a popup or a dialog. */
export function SessionChoices(props: SessionChoicesProps) {
  const { harnesses, sessions = [], noRenew, onRenew, onNew, onOpen, onDone } = props;
  const t = useT();
  const id = useId();
  const searching = (props.query ?? "").trim() !== "";
  const hits = searching ? sessions.filter((session) => session.title.toLowerCase().includes((props.query ?? "").trim().toLowerCase())) : [];
  const choices: Choice[] = searching
    ? hits.map((hit) => ({ kind: "session", id: hit.id }))
    : [...(noRenew ? [] : [{ kind: "renew" } as const]), ...harnesses.filter((harness) => harness.ready).map((harness) => ({ kind: "harness", id: harness.id }) as const)];
  const [active, setActive] = useState(0);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (props.focusFirst) {
      document.getElementById(`${id}-0`)?.focus();
    }
  }, [props.focusFirst, id]);
  const focusAt = (at: number) => {
    setActive(at);
    document.getElementById(`${id}-${at}`)?.focus();
  };
  const indexOf = (choice: Choice): number => choices.findIndex((candidate) => candidate.kind === choice.kind && ("id" in candidate && "id" in choice ? candidate.id === choice.id : true));
  const pick = (choice: Choice) => {
    onDone?.();
    if (choice.kind === "renew") {
      onRenew();
    } else if (choice.kind === "harness") {
      onNew(choice.id);
    } else {
      onOpen?.(choice.id);
    }
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const at = Math.max(0, Math.min(choices.length - 1, active + (event.key === "ArrowDown" ? 1 : -1)));
      if (event.key === "ArrowUp" && active === 0) {
        field.current?.focus();
      } else {
        focusAt(at);
      }
    }
  };
  const row = (choice: Choice, children: React.ReactNode, disabled = false) => {
    const at = indexOf(choice);
    return (
      <button
        key={`${choice.kind}-${"id" in choice ? choice.id : ""}`}
        id={disabled ? undefined : `${id}-${at}`}
        type="button"
        className={menu.item}
        role="menuitem"
        aria-disabled={disabled || undefined}
        tabIndex={disabled ? -1 : at === active ? 0 : -1}
        data-active={!disabled && at === active ? true : undefined}
        onKeyDown={onKey}
        onClick={() => (disabled ? undefined : pick(choice))}
        onFocus={() => (disabled ? undefined : setActive(at))}
      >
        {children}
      </button>
    );
  };
  return (
    <div className={css.choices}>
      {props.onQuery ? (
        <div className={css.search}>
          <Icon name="search" size={14} />
          <input
            ref={field}
            className={css.input}
            type="search"
            aria-label="Search sessions"
            placeholder={t("Search sessions")}
            value={props.query ?? ""}
            onChange={(event) => {
              props.onQuery?.(event.target.value);
              setActive(0);
            }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown" && choices.length > 0) {
                event.preventDefault();
                focusAt(0);
              }
            }}
          />
        </div>
      ) : null}
      {/* With no match there is no item to hold: the menu role waits for one (a menu needs children). */}
      <div className={menu.list} role={searching && hits.length === 0 ? undefined : "menu"} aria-label={searching && hits.length === 0 ? undefined : "New session"}>
        {searching ? (
          hits.length > 0 ? (
            hits.map((hit) =>
              row(
                { kind: "session", id: hit.id },
                <>
                  <Icon name="message" size={14} />
                  <span className={menu.itemText}>
                    <span className={menu.itemLabel}>{hit.title}</span>
                  </span>
                  <span className={menu.itemHint}>{hit.when}</span>
                </>,
              ),
            )
          ) : (
            <div className={css.none} role="status">
              No session matches
            </div>
          )
        ) : (
          <>
            {noRenew
              ? null
              : row(
                  { kind: "renew" },
                  <>
                    <Icon name="refresh" size={14} />
                    <span className={menu.itemText}>
                      <span className={menu.itemLabel}>Renew Home session</span>
                    </span>
                    <span className={menu.itemHint}>starts fresh</span>
                  </>,
                )}
            <div className={css.group} role="presentation">
              New session with:
            </div>
            {harnesses.map((harness) =>
              row(
                { kind: "harness", id: harness.id },
                <>
                  <HarnessIcon harness={harness.id} size={16} decorative />
                  <span className={menu.itemText}>
                    <span className={menu.itemLabel}>{harness.name}</span>
                    {harness.ready ? null : <span className={menu.itemDetail}>{harness.reason ?? "Not set up"}</span>}
                  </span>
                  {harness.ready ? <span className={menu.itemHint}>Ready</span> : null}
                </>,
                !harness.ready,
              ),
            )}
          </>
        )}
      </div>
    </div>
  );
}

export interface NewSessionMenuProps extends Omit<SessionChoicesProps, "focusFirst" | "onDone" | "query" | "onQuery"> {
  label?: string | undefined;
  defaultOpen?: boolean | undefined;
  /** For the gallery: the search text the menu starts with. */
  startQuery?: string | undefined;
  disabled?: boolean | undefined;
}

/** The "New session" button and the popup it opens. */
export function NewSessionMenu({ label = "New session", defaultOpen = false, startQuery = "", disabled, ...rest }: NewSessionMenuProps) {
  const { platform } = useDevice();
  const id = useId();
  const [open, setOpen] = useState(defaultOpen);
  const [query, setQuery] = useState(startQuery);
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const close = useCallback(() => setOpen(false), []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "end", platform === "app");
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.trigger}
        data-touch={platform === "app" || undefined}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? `${id}-popup` : undefined}
        disabled={disabled}
        onClick={() => {
          setQuery("");
          setOpen((was) => !was);
        }}
      >
        <Icon name="plus" size={14} />
        <span>{label}</span>
        <Icon name="chevronDown" size={14} />
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div id={`${id}-popup`} className={`${menu.popup} ${css.popup}`} ref={popup} style={style} data-sheet={sheet || undefined} data-platform={platform} data-menu>
            <SessionChoices {...rest} query={query} onQuery={setQuery} onDone={close} />
          </div>
        </Portal>
      ) : null}
    </>
  );
}
