import { useCallback, useId, useState } from "react";
import { useT } from "../../i18n";
import css from "./detailspopover.module.css";
import menu from "./menu.module.css";
import { Portal, usePopup } from "./menu";

// A word in a row of a table that opens a small card with everything the row knows (a trial's parameters and its
// figures), so the row stays one line. The popup is the one of the menus: Escape, a press outside and the focus
// back to the button are layers.ts's, not a listener of its own.

export interface DetailGroup {
  /** The group's heading: "Parameters", "Out-of-sample". */
  title: string;
  items: readonly { label: string; value: string }[];
}

export interface DetailsPopoverProps {
  /** What the button shows (the row's name). It starts the button's accessible name. */
  text: string;
  /** The card's heading and name. */
  title: string;
  groups: readonly DetailGroup[];
  /** -1 takes the button out of the tab order (a table row is the tab stop). */
  tab?: 0 | -1 | undefined;
  mono?: boolean | undefined;
  /** For the gallery: the card is open at first. */
  defaultOpen?: boolean | undefined;
}

export function DetailsPopover({ text, title, groups, tab, mono, defaultOpen }: DetailsPopoverProps) {
  const t = useT();
  const id = useId();
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const [open, setOpen] = useState(Boolean(defaultOpen));
  const close = useCallback(() => setOpen(false), []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "start");
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.trigger}
        data-mono={mono || undefined}
        tabIndex={tab}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${id}-details` : undefined}
        aria-label={`${text}, ${t("details")}`}
        onClick={(event) => {
          event.stopPropagation();
          setOpen((was) => !was);
        }}
        onDoubleClick={(event) => event.stopPropagation()}
      >
        {text}
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div ref={popup} id={`${id}-details`} className={`${menu.popup} ${css.popup}`} style={style} data-sheet={sheet || undefined} role="dialog" aria-label={title}>
            <div className={css.title}>{title}</div>
            {groups.map((group) => (
              <section key={group.title} className={css.group} aria-label={group.title}>
                <div className={css.heading}>{group.title}</div>
                <dl className={css.list}>
                  {group.items.map((item) => (
                    <div key={item.label} className={css.item}>
                      <dt className={css.label}>{item.label}</dt>
                      <dd className={css.value}>{item.value}</dd>
                    </div>
                  ))}
                </dl>
              </section>
            ))}
          </div>
        </Portal>
      ) : null}
    </>
  );
}
