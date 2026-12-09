import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import { useDevice } from "./device";
import css from "./tabs.module.css";

// Tabs inside a screen (Spec 16 section 17): one tablist that holds the tabs and nothing else, and the panel
// of the selected tab. The arrow keys, Home and End move between the tabs, as the ARIA pattern says.

export interface TabOption {
  id: string;
  label: string;
  /** A number beside the label: how many items the tab holds. */
  count?: number | undefined;
}

export interface TabsProps {
  /** The tablist's name, read by screen readers. */
  label: string;
  tabs: readonly TabOption[];
  active: string;
  onSelect: (id: string) => void;
  /** The panel of the active tab. */
  children: ReactNode;
}

export function Tabs({ label, tabs, active, onSelect, children }: TabsProps) {
  const prefix = useId();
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
  return (
    <div className={css.tabs}>
      <div role="tablist" aria-label={label} className={css.list} data-touch={platform === "app" || undefined}>
        {tabs.map((tab, index) => (
          <button
            key={tab.id}
            ref={(element) => {
              buttons.current[index] = element;
            }}
            id={`${prefix}-tab-${tab.id}`}
            type="button"
            role="tab"
            aria-selected={tab.id === active}
            aria-controls={`${prefix}-panel`}
            tabIndex={tab.id === active ? 0 : -1}
            className={css.tab}
            onClick={() => onSelect(tab.id)}
            onKeyDown={(event) => onKeyDown(event, index)}
          >
            {tab.label}
            {tab.count !== undefined ? " " : null}
            {tab.count !== undefined ? <span className={css.count}>{tab.count}</span> : null}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${prefix}-panel`} aria-labelledby={`${prefix}-tab-${active}`} className={css.panel}>
        {children}
      </div>
    </div>
  );
}
