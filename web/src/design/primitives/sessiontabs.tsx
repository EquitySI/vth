import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./sessiontabs.module.css";
import { Spinner } from "./spinner";

// The sessions of the agent you are talking to, as tabs on the chat page: Home first and pinned (it can be renewed,
// never renamed or deleted), the others after it, and the "New session" menu at the end. One tablist; the arrow keys move
// between tabs. `more` is a place for what does not fit (the list of every chat, with its search).

export interface SessionTab {
  id: string;
  title: string;
  /** Home: a pin before the name. */
  pinned?: boolean | undefined;
  /** An answer is being written in it. */
  busy?: boolean | undefined;
}

export interface SessionTabsProps {
  label: string;
  tabs: readonly SessionTab[];
  active: string | null;
  onSelect: (id: string) => void;
  /** The "New session" menu: renew Home, or start a session with a harness. */
  create: ReactNode;
  more?: ReactNode;
}

export function SessionTabs({ label, tabs, active, onSelect, create, more }: SessionTabsProps) {
  const { platform } = useDevice();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const move = (to: number) => {
    const index = (to + tabs.length) % tabs.length;
    const next = tabs[index];
    if (next) {
      onSelect(next.id);
      buttons.current[index]?.focus();
    }
  };
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const keys: Record<string, number> = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 };
    const to = keys[event.key];
    if (to !== undefined) {
      event.preventDefault();
      move(to);
    }
  };
  const touch = platform === "app" || undefined;
  return (
    <div className={css.bar}>
      <div role="tablist" aria-label={label} className={css.list}>
        {tabs.map((tab, index) => (
          <button
            key={tab.id}
            ref={(element) => {
              buttons.current[index] = element;
            }}
            type="button"
            role="tab"
            aria-selected={tab.id === active}
            tabIndex={tab.id === active || (active === null && index === 0) ? 0 : -1}
            className={css.tab}
            data-touch={touch}
            title={tab.title}
            onClick={() => onSelect(tab.id)}
            onKeyDown={(event) => onKeyDown(event, index)}
          >
            {tab.pinned ? <Icon name="pin" size={14} /> : null}
            <span className={css.name} dir="auto">
              {tab.title}
            </span>
            {tab.busy ? <Spinner size="sm" label="Replying" /> : null}
          </button>
        ))}
      </div>
      <div className={css.end}>
        {create}
        {more}
      </div>
    </div>
  );
}
