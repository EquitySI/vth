import { useCallback, useId, useState } from "react";
import { useT } from "../../i18n";
import { Icon, type IconName } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import css from "./statuschip.module.css";

// What state a row is in: a word, an icon and a tint, never colour alone. One chip for every list (a run's status, a
// dataset's state, a strategy's state). A chip with a `reason` is a button that opens a small popover with it, so a
// failure's text does not make its row taller. The popup is the one of the menus: Escape, a press outside and the
// focus back to the chip are layers.ts's, not a listener of its own.

export type StatusTone = "success" | "danger" | "warning" | "info" | "muted";

export interface StatusChipProps {
  /** The word: "Failed". */
  label: string;
  tone: StatusTone;
  /** The icon; each tone has one. */
  icon?: IconName | undefined;
  /** Why: the chip opens a popover that says it. */
  reason?: string | undefined;
  /** The popover's heading, "Why it failed". */
  reasonTitle?: string | undefined;
  /** -1 takes the chip's button out of the tab order (a table row is the tab stop). */
  tab?: 0 | -1 | undefined;
  /** For the gallery: the popover is open at first. */
  defaultOpen?: boolean | undefined;
}

const ICONS: Record<StatusTone, IconName> = { success: "check", danger: "alert", warning: "alert", info: "clock", muted: "circle" };

export function StatusChip({ label, tone, icon, reason, reasonTitle, tab, defaultOpen }: StatusChipProps) {
  const t = useT();
  const id = useId();
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const [open, setOpen] = useState(Boolean(defaultOpen));
  const close = useCallback(() => setOpen(false), []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "start");
  const content = (
    <>
      <Icon name={icon ?? ICONS[tone]} size={14} />
      <span className={css.word}>{label}</span>
    </>
  );
  if (reason === undefined) {
    return (
      <span className={css.chip} data-tone={tone}>
        {content}
      </span>
    );
  }
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.chip}
        data-tone={tone}
        data-ask
        tabIndex={tab}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${id}-why` : undefined}
        aria-label={`${t(label)}. ${t("Why")}`}
        onClick={(event) => {
          event.stopPropagation();
          setOpen((was) => !was);
        }}
        onDoubleClick={(event) => event.stopPropagation()}
      >
        {content}
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div ref={popup} id={`${id}-why`} className={`${menu.popup} ${css.popup}`} style={style} data-sheet={sheet || undefined} role="dialog" aria-label={reasonTitle ?? label}>
            <div className={css.title}>{reasonTitle ?? label}</div>
            <p className={css.reason} dir="auto">
              {reason}
            </p>
          </div>
        </Portal>
      ) : null}
    </>
  );
}
