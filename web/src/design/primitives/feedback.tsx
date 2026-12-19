import { useEffect, useId, useRef, type ReactNode } from "react";
import { Button, type ButtonProps } from "./controls";
import { useDevice } from "./device";
import { Icon, type IconName } from "./icons";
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
}

/** A short status. Its meaning is in the label, never in the color alone. */
export function Badge({ label, tone = "default", dot = false, icon, announce = false, quiet = false }: BadgeProps) {
  const badge = (
    <span className={css.badge} data-tone={tone} data-quiet={quiet || undefined}>
      {dot ? <span className={css.dot} aria-hidden="true" /> : null}
      {icon ? <Icon name={icon} size={14} /> : null}
      <span>{label}</span>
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
}

/** A modal question. It takes the focus when it opens and closes on Escape. */
export function Dialog({ title, children, actions, onClose, tone = "default", icon, size = "default", dismissible = true, note }: DialogProps) {
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  // Focus moves in once, when the dialog opens, and goes back to what opened it. It must not move on a later
  // render: that would take the cursor out of a field while it is typed in.
  useEffect(() => {
    const opener = document.activeElement;
    if (!ref.current?.contains(opener)) {
      ref.current?.focus();
    }
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) {
        opener.focus();
      }
    };
  }, []);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && dismissible) {
        onClose();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose, dismissible]);
  return (
    <div className={css.scrim}>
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
        <div className={css.dialogActions}>{actions}</div>
      </div>
    </div>
  );
}
