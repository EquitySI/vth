import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import { useBusy, useSlowTitle } from "./busy";
import { useDevice } from "./device";
import { Spinner } from "./spinner";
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
  /** A promise it returns, or the reads the change starts, keep the pressed tab busy until the answer arrives. */
  onSelect: (id: string) => unknown;
  /** The id of the tab pressed whose page is on its way: it shows a spinner and the list takes no second press. Left out,
   * the list works it out from `onSelect`. */
  pending?: string | undefined;
  /** The wait has lasted `SLOW_PRESS_MS`, drawn so (the gallery): the tab pressed has the title "Still working...". */
  slow?: boolean | undefined;
  /** The tabs' names are somebody's own and may be any length (a plugin's): each is cut with an ellipsis and its whole name is its title. */
  fit?: boolean | undefined;
  /** The panel of the active tab. */
  children: ReactNode;
}

export function Tabs({ label, tabs, active, onSelect, pending, slow = false, fit = false, children }: TabsProps) {
  const prefix = useId();
  const { platform } = useDevice();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const { busy, slow: waitedLong, detail, press } = useBusy({ key: `tabs:${label}`, supersede: true });
  const waiting = pending ?? (busy ? (detail ?? active) : undefined);
  const slowTitle = useSlowTitle(waiting !== undefined && (slow || waitedLong));
  // Only the tab that was pressed is busy and takes no second press. Another tab goes through at once and takes its place.
  const choose = (id: string) => {
    if (waiting !== id) {
      press(() => onSelect(id), id);
    }
  };
  const move = (to: number) => {
    const index = (to + tabs.length) % tabs.length;
    const next = tabs[index];
    if (next) {
      choose(next.id);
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
      <div role="tablist" aria-label={label} aria-busy={waiting !== undefined || undefined} className={css.list} data-touch={platform === "app" || undefined} data-fit={fit || undefined}>
        {tabs.map((tab, index) => (
          <button
            key={tab.id}
            ref={(element) => {
              buttons.current[index] = element;
            }}
            id={`${prefix}-tab-${index}`}
            type="button"
            role="tab"
            aria-selected={tab.id === active}
            aria-controls={`${prefix}-panel`}
            aria-disabled={waiting === tab.id || undefined}
            tabIndex={tab.id === active ? 0 : -1}
            className={css.tab}
            title={waiting === tab.id && slowTitle ? slowTitle : fit ? tab.label : undefined}
            onClick={() => choose(tab.id)}
            onKeyDown={(event) => onKeyDown(event, index)}
          >
            <span className={css.slot} aria-hidden="true">
              {waiting === tab.id ? <Spinner size="sm" /> : null}
            </span>
            {fit ? <span className={css.name}>{tab.label}</span> : tab.label}
            {tab.count !== undefined ? " " : null}
            {tab.count !== undefined ? <span className={css.count}>{tab.count}</span> : null}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${prefix}-panel`} aria-labelledby={`${prefix}-tab-${Math.max(0, tabs.findIndex((tab) => tab.id === active))}`} className={css.panel}>
        {children}
      </div>
    </div>
  );
}
