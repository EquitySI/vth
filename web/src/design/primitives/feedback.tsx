import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Button, type ButtonProps } from "./controls";
import { useDevice } from "./device";
import { Icon, type IconName } from "./icons";
import { useLayer, useScrim } from "./layers";
import css from "./feedback.module.css";
import { Heading, Text, type Tone } from "./text";

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

export interface BadgeProps {
  label: string;
  tone?: Tone | undefined;
  /** A dot before the label: a state that holds (live, halted); the label still says it. */
  dot?: boolean | undefined;
  icon?: IconName | undefined;
  /** Read the label out when it changes (a live status), politely. */
  announce?: boolean | undefined;
  /** An outline instead of a tint: the less important of two badges. */
  quiet?: boolean | undefined;
  /** The label is somebody's own word (a tag of an entry), never ours: it is not translated. */
  verbatim?: boolean | undefined;
  /** Never wider than the room around it: a long label is cut with an ellipsis and the whole label is its title. */
  fit?: boolean | undefined;
}

/** A short status. Its meaning is in the label, never in the color alone. */
export function Badge({ label, tone = "default", dot = false, icon, announce = false, quiet = false, verbatim = false, fit = false }: BadgeProps) {
  const badge = (
    <span className={css.badge} data-tone={tone} data-quiet={quiet || undefined} data-fit={fit || undefined} title={fit ? label : undefined}>
      {dot ? <span className={css.dot} aria-hidden="true" /> : null}
      {icon ? <Icon name={icon} size={14} /> : null}
      <span translate={verbatim ? "no" : undefined}>{label}</span>
    </span>
  );
  return announce ? <span role="status">{badge}</span> : badge;
}

type Action = Pick<ButtonProps, "label" | "onPress"> & { variant?: ButtonProps["variant"] };

export interface NoticeProps {
  title: string;
  tone?: "info" | "success" | "warning" | "danger" | undefined;
  children?: ReactNode | undefined;
  action?: Action | undefined;
  secondaryAction?: Action | undefined;
  /** A bar across the top of a screen or the app (a connection banner), not a card in the flow. */
  banner?: boolean | undefined;
  /** Replace the default icon. */
  icon?: IconName | undefined;
}

const noticeIcon: Record<NonNullable<NoticeProps["tone"]>, IconName> = {
  info: "info",
  success: "check",
  warning: "alert",
  danger: "alert",
};

/** A message about the screen's state. A danger notice is an alert; the others are read politely. */
export function Notice({ title, tone = "info", children, action, secondaryAction, banner = false, icon }: NoticeProps) {
  return (
    <div className={css.notice} data-tone={tone} data-banner={banner || undefined} role={tone === "danger" ? "alert" : "status"}>
      <span className={css.noticeIcon}>
        <Icon name={icon ?? noticeIcon[tone]} size={16} />
      </span>
      <div className={css.noticeBody}>
        <span className={css.noticeTitle}>{title}</span>
        {children ? <Text>{children}</Text> : null}
        {action || secondaryAction ? (
          <div className={css.noticeActions}>
            {action ? <Button size="sm" variant={action.variant ?? "secondary"} label={action.label} onPress={action.onPress} /> : null}
            {secondaryAction ? (
              <Button size="sm" variant={secondaryAction.variant ?? "ghost"} label={secondaryAction.label} onPress={secondaryAction.onPress} />
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}

export interface EmptyStateProps {
  title: string;
  children?: ReactNode | undefined;
  icon?: IconName | undefined;
  action?: Action | undefined;
  secondaryAction?: Action | undefined;
  headingLevel?: 2 | 3 | undefined;
}

/** Nothing to show yet: what will appear here and how it gets here. Never a blank page. The PC's empty state is a
 * sentence and its action under it as a button, with no picture: the one look of every PC page. */
export function EmptyState({ title, children, icon = "info", action, secondaryAction, headingLevel = 2 }: EmptyStateProps) {
  const { platform } = useDevice();
  return (
    <div className={css.empty}>
      {platform === "pc" ? null : (
        <span className={css.emptyIcon}>
          <Icon name={icon} size={18} />
        </span>
      )}
      <Heading level={headingLevel}>{title}</Heading>
      {children ? <div className={css.emptyText}>{children}</div> : null}
      {action || secondaryAction ? (
        <div className={css.emptyActions}>
          {action ? <Button variant={action.variant ?? "primary"} label={action.label} onPress={action.onPress} /> : null}
          {secondaryAction ? (
            <Button variant={secondaryAction.variant ?? "ghost"} label={secondaryAction.label} onPress={secondaryAction.onPress} />
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Tab and Shift+Tab stay inside the dialog: from its last control to its first, and back. */
function trapFocus(event: KeyboardEvent, dialog: HTMLElement | null): void {
  if (!dialog) {
    return;
  }
  const inside = [...dialog.querySelectorAll<HTMLElement>(FOCUSABLE)];
  const first = inside[0];
  const last = inside[inside.length - 1];
  if (!first || !last) {
    event.preventDefault();
    return;
  }
  const active = document.activeElement;
  if (!dialog.contains(active)) {
    event.preventDefault();
    first.focus();
  } else if (event.shiftKey && (active === first || active === dialog)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}

/** The dialogs open now, the top one last: only the top one takes Tab and Ctrl+Enter. */
const openDialogs: HTMLElement[] = [];

const STAYS_OPEN = "It stays open until the action is done.";
const NOT_SAVED = "Your changes are not saved. Use Close or press Escape to discard them.";

export interface DialogProps {
  title: string;
  children: ReactNode;
  /** The buttons, last one the main action. */
  actions: ReactNode;
  onClose: () => void;
  tone?: "default" | "danger" | undefined;
  /** Wide screens show a dialog in the middle; a phone shows it as a sheet from the bottom. */
  icon?: IconName | undefined;
  /** A dialog that holds a whole screen's worth, such as an alpha with its chart and source (wide), or a review of
   * facts and long ids that the default width would wrap (medium). Both keep the title and the buttons in view. */
  size?: "default" | "medium" | "wide" | undefined;
  /** False while an action it asked for is on its way: Close is disabled and Escape does nothing. */
  dismissible?: boolean | undefined;
  /** What stays above the buttons, outside what scrolls: why a button is off, a field that unlocks it. */
  note?: ReactNode | undefined;
  /** Ctrl+Enter (Cmd+Enter) in the dialog runs the main action: a form's Create. */
  /** The focus starts on the first button (Cancel), not on the dialog: for a dialog whose main action is hard to undo. */
  focusFirstAction?: boolean | undefined;
  onCommit?: (() => void) | undefined;
}

/** A modal question. It takes the focus when it opens and closes on Escape or a press on the dimmed page behind it, and the focus
 * goes back to what opened it; Tab stays inside it. Two cases it does not close, and says why: while an action it asked for is
 * on its way (`dismissible` is false), and, for a press behind it only, once something was typed or changed in it (a press by
 * mistake must not throw a form away; Escape and Close still do, on purpose). */
export function Dialog({ title, children, actions, onClose, tone = "default", icon, size = "default", dismissible = true, note, focusFirstAction = false, onCommit }: DialogProps) {
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  // Focus moves in once, when the dialog opens, and goes back to what opened it. It must not move on a later
  // render: that would take the cursor out of a field while it is typed in.
  useEffect(() => {
    const opener = document.activeElement;
    if (!ref.current?.contains(opener)) {
      const first = focusFirstAction ? ref.current?.querySelector<HTMLElement>("[data-actions] button:not([disabled])") : null;
      (first ?? ref.current)?.focus();
    }
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) {
        opener.focus();
      }
    };
    // Focus is taken once, when the dialog opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const [why, setWhy] = useState<string | null>(null);
  // Something was typed or changed in it: a press behind it is then no longer a way out.
  const dirty = useRef(false);
  useEffect(() => {
    const box = ref.current;
    const touch = () => {
      dirty.current = true;
    };
    box?.addEventListener("input", touch);
    box?.addEventListener("change", touch);
    return () => {
      box?.removeEventListener("input", touch);
      box?.removeEventListener("change", touch);
    };
  }, []);
  useLayer(true, { onEscape: onClose, canClose: dismissible, onBlocked: () => setWhy(STAYS_OPEN) });
  const commit = useRef(onCommit);
  useEffect(() => {
    commit.current = onCommit;
  });
  useEffect(() => {
    const box = ref.current;
    if (!box) {
      return undefined;
    }
    openDialogs.push(box);
    const onKey = (event: KeyboardEvent) => {
      if (openDialogs[openDialogs.length - 1] !== box) {
        return;
      }
      if (event.key === "Tab") {
        trapFocus(event, box);
      } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && commit.current && box.contains(document.activeElement)) {
        event.preventDefault();
        commit.current();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      openDialogs.splice(openDialogs.indexOf(box), 1);
      document.removeEventListener("keydown", onKey);
    };
  }, []);
  const scrim = useScrim(
    onClose,
    () => dismissible && !dirty.current,
    () => setWhy(dismissible ? NOT_SAVED : STAYS_OPEN),
  );
  return (
    <div className={css.scrim} {...scrim}>
      <div
        ref={ref}
        className={css.dialog}
        data-tone={tone}
        data-size={size === "default" ? undefined : size}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <div className={css.dialogHead}>
          {icon ? (
            <span className={css.dialogIcon} data-tone={tone}>
              <Icon name={icon} size={16} />
            </span>
          ) : null}
          <h2 id={titleId} className={css.dialogTitle}>
            {title}
          </h2>
          <Button label="Close" iconOnly icon="close" variant="ghost" disabled={!dismissible} onPress={onClose} />
        </div>
        {size !== "default" ? (
          <div className={css.dialogBody} role="region" aria-label={`Details of ${title}`} {...scrollable}>
            {children}
          </div>
        ) : (
          <div className={css.dialogBody}>{children}</div>
        )}
        {note ? <div className={css.dialogNote}>{note}</div> : null}
        {why ? (
          <div className={css.dialogNote} role="status">
            {why}
          </div>
        ) : null}
        <div className={css.dialogActions} data-actions>
          {actions}
        </div>
      </div>
    </div>
  );
}
