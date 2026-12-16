import type { ReactNode } from "react";
import { useT } from "../i18n";
import { Button } from "../../../design/primitives/controls";
import { Icon } from "../../../design/primitives/icons";
import css from "./viewparts.module.css";

// The parts of a worker plugin's view that no other primitive is (PLG-49). The host draws what a plugin sends; none of it is the
// host's own words, so it must never reach the translator: `Verbatim` is the root of a view.

/** What a plugin sent: everything inside is left as it is, whatever the language (it is data, not a catalog string). The host's own
 * words inside it are translated by the part that writes them (`useT`). */
export function Verbatim({ children }: { children: ReactNode }) {
  return (
    <div className={css.verbatim} translate="no">
      {children}
    </div>
  );
}

export interface ScrollBoxProps {
  /** What it is, for a screen reader: the region takes the focus so a keyboard can scroll it. */
  label: string;
  /** In px. */
  height?: number | undefined;
  children: ReactNode;
}

/** A region that scrolls inside itself, both ways: a tree too big for the page keeps its own scroll. */
// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

export function ScrollBox({ label, height, children }: ScrollBoxProps) {
  return (
    <div className={css.scroll} role="region" aria-label={label} {...scrollable} style={height ? { maxHeight: height } : undefined}>
      {children}
    </div>
  );
}

export interface ControlStatusProps {
  /** `pending`: the press was sent and the plugin has not answered; `noanswer`: it did not answer within 3 s. */
  state: "pending" | "noanswer";
  /** Press again: only with `noanswer`. */
  onRetry?: (() => void) | undefined;
}

/** The line after a control that was pressed: a spinner and "Sending", or "No answer" and Retry. It sits beside its control, so Retry
 *  needs no other name (the control's label is the plugin's text, which the host never passes to its translator). */
export function ControlStatus({ state, onRetry }: ControlStatusProps) {
  const t = useT();
  return (
    <span className={css.status} data-state={state} role="status">
      {state === "pending" ? (
        <>
          <span className={css.spin} aria-hidden="true" />
          <span>{t("Sending")}</span>
        </>
      ) : (
        <>
          <Icon name="alert" size={14} />
          <span>{t("No answer")}</span>
          {onRetry ? <Button size="sm" variant="ghost" label={t("Retry")} onPress={onRetry} /> : null}
        </>
      )}
    </span>
  );
}
