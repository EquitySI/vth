import { Button } from "./controls";
import { Icon, type IconName } from "./icons";
import css from "./toast.module.css";

// The toasts of the PC (Spec 16 section 18.34): an in-page note for each new alert of severity warning or critical,
// at most three at once and then one line "and N more". The severity is a word and an icon as well as a colour. A
// toast stays until it is closed or opened: it is read out politely, and it never moves while a person reads it.

export interface ToastItem {
  id: string;
  tone: "info" | "warning" | "danger";
  icon: IconName;
  /** The severity word and what it is about: "Critical: binance:main halted". */
  title: string;
  /** One line of what happened. */
  text: string;
  actionLabel: string;
  onAction: () => void;
  onDismiss: () => void;
}

export interface ToastStackProps {
  label: string;
  toasts: readonly ToastItem[];
  /** The line under the toasts when more arrived than fit: "and 2 more". */
  more?: string | undefined;
}

export function ToastStack({ label, toasts, more }: ToastStackProps) {
  if (toasts.length === 0) {
    return null;
  }
  return (
    <section className={css.stack} aria-label={label}>
      <div className={css.live} role="status">
        {toasts.map((toast) => (
          <div key={toast.id} className={css.toast} data-tone={toast.tone}>
            <span className={css.icon}>
              <Icon name={toast.icon} size={20} />
            </span>
            <div className={css.body}>
              <span className={css.title}>{toast.title}</span>
              <span className={css.text}>{toast.text}</span>
              <div className={css.actions}>
                <Button size="sm" variant="secondary" label={toast.actionLabel} context={toast.title} onPress={toast.onAction} />
                <Button size="sm" variant="ghost" icon="close" iconOnly label="Dismiss" context={toast.title} onPress={toast.onDismiss} />
              </div>
            </div>
          </div>
        ))}
        {more ? <span className={css.more}>{more}</span> : null}
      </div>
    </section>
  );
}
